"""FR-01 ticket classification using LangChain and a configurable Groq model.

This module is intentionally independent of RAG retrieval and resolution generation.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Protocol

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field, ValidationError

from app.config import Settings
from app.schemas import ClassificationResult, TicketInput
from app.security import UNTRUSTED_SYSTEM_GUARD, wrap_untrusted_ticket
from app.taxonomy import (
    BusinessImpact,
    TicketCategory,
    TicketPriority,
    TicketUrgency,
    compute_priority,
    format_taxonomy_for_prompt,
    is_valid_subcategory,
    normalize_category,
    normalize_priority,
    normalize_subcategory,
)

logger = logging.getLogger(__name__)

_AMBIGUOUS_PHRASE_RE = re.compile(
    r"\b(something\s+broken|not\s+working|feels\s+weird|please\s+check|help\s+needed|"
    r"forgot\s+to\s+screenshot|unknown\s+error)\b",
    re.IGNORECASE,
)


class ClassifierProtocol(Protocol):
    """Interface for ticket classification providers."""

    def classify(self, ticket: TicketInput) -> ClassificationResult:
        """Classify an incoming ticket against the defined taxonomy."""
        ...


class RawClassificationDraft(BaseModel):
    """Structured JSON schema requested from the Groq LLM before validation."""

    category: str = Field(..., description="One of the allowed top-level taxonomy categories.")
    subcategory: str = Field(..., description="Allowed subcategory under the chosen category.")
    business_impact: str = Field(
        default="Individual",
        description="Assessed operational scope: Enterprise, Department, or Individual.",
    )
    urgency: str = Field(
        default="Medium",
        description="Time sensitivity: High, Medium, or Low.",
    )
    priority: str = Field(
        default="Medium",
        description="Priority derived from Business Impact x Urgency: Critical, High, Medium, or Low.",
    )
    intent: str | None = Field(default=None, description="Short statement of the user's goal.")
    llm_self_confidence: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description="Model self-assessed confidence before heuristic calibration.",
    )
    reason: str = Field(..., description="Concise classification reason for internal evaluation.")
    is_ambiguous: bool = Field(
        default=False,
        description="True when ticket lacks concrete diagnostic signals or could fit multiple categories.",
    )
    missing_details: list[str] = Field(
        default_factory=list,
        description="Important missing details needed for confident triage.",
    )


_CLASSIFIER_SYSTEM_PROMPT = (
    "You are an enterprise IT service management ticket classifier.\n"
    f"{UNTRUSTED_SYSTEM_GUARD}\n\n"
    "Classify the ticket strictly using the taxonomy and priority rules below.\n"
    "{taxonomy}\n\n"
    "Priority Rules (Business Impact x Urgency):\n"
    "- Enterprise + High/Medium -> Critical; Enterprise + Low -> High\n"
    "- Department + High -> Critical; Department + Medium -> High; Department + Low -> Medium\n"
    "- Individual + High -> High; Individual + Medium -> Medium; Individual + Low -> Low\n\n"
    "Assess `business_impact` (Enterprise, Department, Individual) and `urgency` (High, Medium, Low) "
    "from the ticket text and `business_impact` field. If the ticket is vague, incomplete, or ambiguous, "
    "set `is_ambiguous=true`, list `missing_details`, and use category `Other` if no domain is clear."
)


def _fallback_classification(reason: str) -> ClassificationResult:
    return ClassificationResult(
        category=TicketCategory.OTHER,
        subcategory="Other",
        priority=TicketPriority.MEDIUM,
        intent=None,
        confidence=0.0,
        rationale=reason,
    )


def _normalize_impact(raw: str | None, ticket_impact_text: str | None) -> BusinessImpact | None:
    """Parse BusinessImpact from LLM output or infer enterprise/department hints from ticket."""
    combined = f"{raw or ''} {ticket_impact_text or ''}".lower()
    if raw:
        cleaned = raw.strip().lower()
        for member in BusinessImpact:
            if member.value.lower() == cleaned:
                return member
    if any(k in combined for k in ("company-wide", "all users", "enterprise", "organization-wide")):
        return BusinessImpact.ENTERPRISE
    if any(k in combined for k in ("department", "team", "floor", "finance", "procurement")):
        return BusinessImpact.DEPARTMENT
    if raw and raw.strip().lower() == "individual":
        return BusinessImpact.INDIVIDUAL
    return None


def _normalize_urgency(raw: str | None) -> TicketUrgency | None:
    if not raw:
        return None
    cleaned = raw.strip().lower()
    for member in TicketUrgency:
        if member.value.lower() == cleaned:
            return member
    return None


def compute_classification_confidence(
    ticket: TicketInput,
    draft: RawClassificationDraft,
    category: TicketCategory,
    exact_category_match: bool,
    exact_subcategory_match: bool,
) -> float:
    """Compute a calibrated heuristic confidence score without trusting raw LLM self-scores.

    Signal breakdown (max 1.00):
    - Ticket signal richness (up to 0.50): description specificity (0.25), symptoms (0.12),
      app/service metadata (0.10), environment/impact metadata (0.03).
    - Taxonomy adherence (up to 0.35): canonical category match (0.20; 0.14 for alias; 0.00 for Other),
      canonical subcategory match (0.15; 0.05 if fallback normalized).
    - Bounded LLM consistency term (up to 0.15): 0.15 * clamp(llm_self_confidence, 0, 1).

    Caps / penalties:
    - Category `Other` or out-of-taxonomy fallback caps confidence at 0.45.
    - Explicit ambiguity (`draft.is_ambiguous`, missing details, or vague phrasing without symptoms/app)
      caps confidence at 0.55 so FR-05 triggers human review.
    """
    desc_len = len(ticket.description.strip())
    desc_score = 0.25 if desc_len >= 35 else (0.15 if desc_len >= 18 else 0.05)
    symptom_score = 0.12 if len(ticket.symptoms) >= 1 else 0.0
    app_svc_score = 0.10 if (ticket.application or ticket.affected_service) else 0.0
    meta_score = 0.03 if (ticket.environment or ticket.business_impact) else 0.0

    if category == TicketCategory.OTHER:
        cat_score = 0.0
    elif exact_category_match:
        cat_score = 0.20
    else:
        cat_score = 0.14

    sub_score = 0.15 if exact_subcategory_match else 0.05

    clamped_llm = max(0.0, min(1.0, float(draft.llm_self_confidence)))
    llm_term = 0.15 * clamped_llm

    raw_score = desc_score + symptom_score + app_svc_score + meta_score + cat_score + sub_score + llm_term

    # Penalize vague or incomplete tickets regardless of LLM overconfidence
    vague_text = bool(_AMBIGUOUS_PHRASE_RE.search(f"{ticket.title} {ticket.description}"))
    sparse_context = not ticket.symptoms and not ticket.application and not ticket.affected_service

    if category == TicketCategory.OTHER:
        raw_score = min(raw_score, 0.45)
    if draft.is_ambiguous or len(draft.missing_details) >= 2 or (vague_text and sparse_context):
        raw_score = min(raw_score, 0.55)
    elif len(draft.missing_details) == 1:
        raw_score = max(0.0, raw_score - 0.08)

    return round(max(0.0, min(1.0, raw_score)), 4)


class GroqTicketClassifier:
    """Classifies IT tickets via LangChain + configurable Groq structured output."""

    def __init__(
        self,
        settings: Settings,
        structured_llm: Any | None = None,
        max_retries: int = 1,
        retry_delay_seconds: float = 0.5,
    ) -> None:
        self._settings = settings
        self._structured_llm = structured_llm
        self._max_retries = max(0, max_retries)
        self._retry_delay_seconds = max(0.0, retry_delay_seconds)
        self._prompt = ChatPromptTemplate.from_messages(
            [
                ("system", _CLASSIFIER_SYSTEM_PROMPT),
                ("human", "Classify the following IT support ticket:\n{ticket_block}"),
            ]
        )

    def _get_structured_llm(self) -> Any:
        if self._structured_llm is None:
            from langchain_groq import ChatGroq

            llm = ChatGroq(
                model=self._settings.groq_model,
                api_key=self._settings.get_groq_api_key(),
                temperature=self._settings.groq_temperature,
                timeout=self._settings.groq_timeout_seconds,
            )
            self._structured_llm = llm.with_structured_output(RawClassificationDraft)
        return self._structured_llm

    def _invoke_with_retry(self, messages: Any) -> Any:
        from groq import APIConnectionError, APITimeoutError, RateLimitError

        llm = self._get_structured_llm()
        attempts = self._max_retries + 1
        last_exc: Exception | None = None

        for attempt in range(attempts):
            try:
                return llm.invoke(messages)
            except (RateLimitError, APIConnectionError, APITimeoutError) as exc:
                last_exc = exc
                if attempt < attempts - 1:
                    if self._retry_delay_seconds > 0:
                        time.sleep(self._retry_delay_seconds)
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def classify(self, ticket: TicketInput) -> ClassificationResult:
        """Run taxonomy classification via Groq, validate taxonomy & priority, and calibrate confidence."""
        if self._structured_llm is None and not self._settings.has_groq_api_key():
            logger.warning(
                "GROQ_API_KEY not configured; classification fallback triggered for ticket_id=%s",
                ticket.ticket_id,
            )
            return _fallback_classification(
                "GROQ_API_KEY is not configured; flagged for human triage."
            )

        try:
            messages = self._prompt.format_messages(
                taxonomy=format_taxonomy_for_prompt(),
                ticket_block=wrap_untrusted_ticket(ticket),
            )
            raw_output = self._invoke_with_retry(messages)
            if raw_output is None:
                return _fallback_classification(
                    "Model returned empty output; flagged for human triage."
                )

            if isinstance(raw_output, RawClassificationDraft):
                draft = raw_output
            elif isinstance(raw_output, ClassificationResult):
                draft = RawClassificationDraft(
                    category=raw_output.category.value,
                    subcategory=raw_output.subcategory,
                    priority=raw_output.priority.value,
                    intent=raw_output.intent,
                    llm_self_confidence=raw_output.confidence,
                    reason=raw_output.rationale or "Classification completed.",
                )
            elif isinstance(raw_output, dict):
                draft = RawClassificationDraft.model_validate(raw_output)
            else:
                draft = RawClassificationDraft.model_validate(raw_output)

            raw_cat_clean = draft.category.strip()
            exact_cat = any(c.value.lower() == raw_cat_clean.lower() for c in TicketCategory)
            category = normalize_category(raw_cat_clean)

            exact_sub = is_valid_subcategory(category, draft.subcategory.strip())
            subcategory = normalize_subcategory(category, draft.subcategory)

            impact = _normalize_impact(draft.business_impact, ticket.business_impact)
            urgency = _normalize_urgency(draft.urgency)
            if impact is not None and urgency is not None:
                priority = compute_priority(impact, urgency)
            else:
                priority = normalize_priority(draft.priority)

            confidence = compute_classification_confidence(
                ticket=ticket,
                draft=draft,
                category=category,
                exact_category_match=exact_cat,
                exact_subcategory_match=exact_sub,
            )

            reason = draft.reason.strip() or "Classified against enterprise IT taxonomy."
            if not exact_cat and category == TicketCategory.OTHER:
                reason = f"Invalid model category '{raw_cat_clean}' mapped to Other. {reason}"

            return ClassificationResult(
                category=category,
                subcategory=subcategory,
                priority=priority,
                intent=draft.intent.strip() if draft.intent else None,
                confidence=confidence,
                rationale=reason,
            )
        except (ValidationError, ValueError, TypeError) as exc:
            logger.warning(
                "Malformed classification output for ticket_id=%s (%s)",
                ticket.ticket_id,
                type(exc).__name__,
            )
            return _fallback_classification(
                "Malformed model classification output; flagged for human triage."
            )
        except Exception as exc:
            logger.warning(
                "Ticket classification provider fallback for ticket_id=%s (%s)",
                ticket.ticket_id,
                type(exc).__name__,
            )
            return _fallback_classification(
                f"Classification provider error ({type(exc).__name__}); flagged for human triage."
            )
