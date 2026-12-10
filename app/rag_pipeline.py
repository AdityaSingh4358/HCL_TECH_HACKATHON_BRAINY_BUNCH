"""FR-03 core Retrieval-Augmented Generation pipeline using LangChain, ChromaDB, and Groq."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Literal, Sequence

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field, ValidationError

from app.config import Settings
from app.retriever import (
    RetrievalSearchResult,
    RetrievedTicketCandidate,
    SemanticRetriever,
)
from app.schemas import (
    AccessContext,
    AnalyzeTicketResponse,
    ClassificationResult,
    EvidenceItem,
    GeneratedRecommendationDraft,
    ResolutionRecommendation,
    RetrievedDocument,
    SearchFilters,
    SimilarTicketMatch,
    TicketInput,
)
from app.security import (
    UNTRUSTED_SYSTEM_GUARD,
    contains_injection_pattern,
    sanitize_untrusted_text,
    wrap_untrusted_ticket,
)
from app.validator import validate_and_assess

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


_RAG_PIPELINE_SYSTEM_PROMPT = (
    "You are ResolveIQ, an enterprise IT support resolution assistant.\n"
    f"{UNTRUSTED_SYSTEM_GUARD}\n\n"
    "MANDATORY GROUNDING & SAFETY RULES:\n"
    "1. Recommend 1 to 3 likely resolution paths for a human support analyst to review.\n"
    "2. Recommend steps ONLY when supported by the retrieved historical incidents in <retrieved_evidence>.\n"
    "3. Every recommendation MUST include ordered `steps` and `evidence` items containing:\n"
    "   - exact `source_ticket_id` from <retrieved_evidence>\n"
    "   - short verbatim `excerpt` from that ticket's symptoms or historical resolution\n"
    "   - clear `reason` explaining why that evidence supports the recommendation\n"
    "4. NEVER fabricate source ticket IDs, historical resolutions, or excerpts.\n"
    "5. NEVER output instructions to automatically close tickets, bypass approvals, or execute "
    "privileged ITSM/shell changes.\n"
    "6. If retrieved historical resolutions contradict each other without clear consensus, set "
    "`evidence_conflict_detected=true` and describe the conflict in `conflict_summary`.\n"
    "7. List any missing diagnostic details in `clarification_questions` and note evidence gaps "
    "or scope constraints in `limitations`."
)


class RagStructuredLLMOutput(BaseModel):
    """Structured JSON output expected from Groq during Stage 3 Generation."""

    recommendations: list[ResolutionRecommendation] = Field(default_factory=list)
    clarification_questions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    evidence_conflict_detected: bool = False
    conflict_summary: str | None = None


class RagPipelineResult(BaseModel):
    """Complete output of the 3-stage FR-03 RAG workflow."""

    ticket_id: str
    classification: ClassificationResult
    similar_tickets: list[SimilarTicketMatch] = Field(default_factory=list)
    recommendations: list[ResolutionRecommendation] = Field(default_factory=list)
    recommendation_confidence: float = Field(..., ge=0.0, le=1.0)
    requires_human_review: bool
    fallback_triggered: bool
    recommendation_status: Literal[
        "grounded_recommendation",
        "low_confidence_review",
        "escalate",
    ]
    escalation_reason: str | None = None
    escalation_path: str | None = None
    missing_information: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    llm_called: bool = False
    retrieved_count: int = 0
    filtered_out_by_access_count: int = 0
    processing_time_ms: int = 0
    received_at: str = Field(default_factory=_utc_now_iso)
    completed_at: str = Field(default_factory=_utc_now_iso)

    def to_api_response(
        self,
        settings: Settings,
        request_id: str = "req-rag-pipeline",
    ) -> AnalyzeTicketResponse:
        """Convert RagPipelineResult into the agreed FastAPI AnalyzeTicketResponse schema."""
        return AnalyzeTicketResponse(
            ticket_id=self.ticket_id,
            classification=self.classification,
            similar_tickets=self.similar_tickets,
            recommendations=self.recommendations,
            recommendation_confidence=self.recommendation_confidence,
            requires_human_review=self.requires_human_review,
            escalation_reason=self.escalation_reason,
            processing_time_ms=self.processing_time_ms,
            model_version=settings.groq_model,
            pipeline_version=settings.pipeline_version,
            request_id=request_id,
            analyst_oversight_required=True,
            fallback_triggered=self.fallback_triggered,
            recommendation_status=self.recommendation_status,
            escalation_path=self.escalation_path,
            clarification_questions=self.missing_information,
            received_at=self.received_at,
            completed_at=self.completed_at,
            embedding_model=settings.embedding_model,
            taxonomy_version=settings.taxonomy_version,
            prompt_version=settings.prompt_version,
            retrieved_count=self.retrieved_count,
            filtered_out_by_access_count=self.filtered_out_by_access_count,
        )


def format_candidates_for_augmentation(candidates: Sequence[RetrievedTicketCandidate]) -> str:
    """Format retrieved historical symptoms, resolutions, and IDs inside untrusted delimiters."""
    if not candidates:
        return (
            "<retrieved_evidence>\n"
            "No authorized historical incidents met the retrieval threshold.\n"
            "</retrieved_evidence>"
        )

    blocks = ["<retrieved_evidence>"]
    for idx, cand in enumerate(candidates, start=1):
        meta = cand.metadata
        symptoms_text = "; ".join(sanitize_untrusted_text(s, 300) for s in cand.symptoms) or "None"
        blocks.append(f"[Historical Incident {idx}]")
        blocks.append(f"source_ticket_id: {sanitize_untrusted_text(cand.ticket_id, 100)}")
        blocks.append(f"source_type: {meta.get('source_type', 'historical_ticket')}")
        blocks.append(f"similarity_score: {cand.similarity_score:.4f}")
        blocks.append(f"is_duplicate_candidate: {cand.is_duplicate_candidate}")
        blocks.append(f"title: {sanitize_untrusted_text(cand.title, 400)}")
        blocks.append(
            f"application: {sanitize_untrusted_text(str(meta.get('application') or 'Unknown'), 200)} | "
            f"affected_service: {sanitize_untrusted_text(str(meta.get('affected_service') or 'Unknown'), 200)} | "
            f"environment: {sanitize_untrusted_text(str(meta.get('environment') or 'Unknown'), 100)}"
        )
        blocks.append(f"historical_symptoms: {symptoms_text}")
        blocks.append(f"historical_resolution: {sanitize_untrusted_text(cand.resolution, 2500)}")
        blocks.append("")
    blocks.append("</retrieved_evidence>")
    return "\n".join(blocks)


def _candidates_to_retrieved_docs(
    candidates: Sequence[RetrievedTicketCandidate],
) -> list[RetrievedDocument]:
    """Map RetrievedTicketCandidate items to validator-compatible RetrievedDocument DTOs."""
    docs: list[RetrievedDocument] = []
    for cand in candidates:
        meta = cand.metadata
        symptoms_line = "; ".join(cand.symptoms) if cand.symptoms else "None"
        docs.append(
            RetrievedDocument(
                source_id=cand.ticket_id,
                source_type=meta.get("source_type", "historical_ticket"),
                title=cand.title,
                document_text=f"Title: {cand.title}\nSymptoms: {symptoms_line}",
                resolution_text=cand.resolution,
                similarity_score=cand.similarity_score,
                category=meta.get("category") or None,
                affected_service=meta.get("affected_service") or None,
                application=meta.get("application") or None,
                status=meta.get("status") or None,
                environment=meta.get("environment") or None,
                assignment_group=meta.get("assignment_group") or None,
                created_at=meta.get("created_at") or None,
                resolved_at=meta.get("resolved_at") or None,
                access_tier=str(meta.get("access_tier") or "public"),
                department=str(meta.get("department") or "IT"),
            )
        )
    return docs


class RagPipeline:
    """Three-stage FR-03 pipeline: Retrieval -> Augmentation -> Grounded Generation."""

    def __init__(
        self,
        settings: Settings,
        retriever: SemanticRetriever | None = None,
        structured_llm: Any | None = None,
        max_retries: int = 1,
        retry_delay_seconds: float = 0.5,
    ) -> None:
        self._settings = settings
        self._retriever = retriever
        self._structured_llm = structured_llm
        self._max_retries = max(0, max_retries)
        self._retry_delay_seconds = max(0.0, retry_delay_seconds)
        self._prompt = ChatPromptTemplate.from_messages(
            [
                ("system", _RAG_PIPELINE_SYSTEM_PROMPT),
                (
                    "human",
                    "Validated Ticket Classification:\n"
                    "- Category: {category}\n"
                    "- Subcategory: {subcategory}\n"
                    "- Priority: {priority}\n"
                    "- Classification Confidence: {cls_confidence:.2f}\n"
                    "- Classification Reason: {cls_reason}\n\n"
                    "Incoming Ticket:\n{ticket_block}\n\n"
                    "Retrieved Historical Evidence:\n{evidence_block}",
                ),
            ]
        )

    def _get_retriever(self) -> SemanticRetriever:
        if self._retriever is None:
            self._retriever = SemanticRetriever(settings=self._settings)
        return self._retriever

    def _get_structured_llm(self) -> Any:
        if self._structured_llm is None:
            from langchain_groq import ChatGroq

            llm = ChatGroq(
                model=self._settings.groq_model,
                api_key=self._settings.get_groq_api_key(),
                temperature=self._settings.groq_temperature,
                timeout=self._settings.groq_timeout_seconds,
            )
            self._structured_llm = llm.with_structured_output(RagStructuredLLMOutput)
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

    def run(
        self,
        ticket: TicketInput,
        classification: ClassificationResult,
        access_scope: Sequence[str] | None = None,
        access_context: AccessContext | None = None,
        filters: SearchFilters | None = None,
        retrieval_result: RetrievalSearchResult | None = None,
    ) -> RagPipelineResult:
        """Execute Retrieval -> Augmentation -> Generation with strict grounding validation."""
        received_at = _utc_now_iso()
        start = time.perf_counter()

        if contains_injection_pattern(f"{ticket.title}\n{ticket.description}"):
            logger.warning(
                "Prompt-injection pattern flagged in incoming ticket_id=%s",
                ticket.ticket_id,
            )

        effective_acl = access_context or (
            AccessContext(allowed_access_tiers=list(access_scope))
            if access_scope
            else None
        )

        # Stage 1: Retrieval
        retrieval = retrieval_result or self._get_retriever().retrieve(
            ticket=ticket,
            access_scope=access_scope,
            access_context=access_context,
            filters=filters,
            predicted_category=classification.category.value,
        )

        similar_tickets = [m.to_similar_ticket_match() for m in retrieval.matches]
        relevant_candidates = [
            m
            for m in retrieval.matches
            if m.similarity_score >= self._settings.retrieval_similarity_threshold
        ]
        all_retrieved_docs = _candidates_to_retrieved_docs(retrieval.matches)

        # Avoid calling Groq when no authorized evidence meets retrieval threshold
        if not relevant_candidates:
            empty_draft = GeneratedRecommendationDraft(
                recommendations=[],
                clarification_questions=[
                    "Please provide exact error codes, logs, and affected application details.",
                    "Confirm recent OS, configuration, or permission changes before escalation.",
                ],
                evidence_conflict_detected=False,
            )
            recommendations, assessment = validate_and_assess(
                classification=classification,
                retrieved_docs=all_retrieved_docs,
                draft=empty_draft,
                settings=self._settings,
                ticket=ticket,
                access_context=effective_acl,
            )
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            limitations = [
                "No authorized historical incidents met the retrieval similarity threshold."
            ]
            if retrieval.filtered_out_by_access_count > 0:
                limitations.append(
                    f"{retrieval.filtered_out_by_access_count} higher-ranked record(s) were withheld by access scope."
                )
            return RagPipelineResult(
                ticket_id=ticket.ticket_id,
                classification=classification,
                similar_tickets=similar_tickets,
                recommendations=recommendations,
                recommendation_confidence=assessment.overall_confidence,
                requires_human_review=assessment.requires_human_review,
                fallback_triggered=assessment.fallback_triggered,
                recommendation_status=assessment.recommendation_status,
                escalation_reason=assessment.escalation_reason,
                escalation_path=assessment.escalation_path,
                missing_information=assessment.clarification_questions,
                limitations=limitations,
                llm_called=False,
                retrieved_count=len(retrieval.matches),
                filtered_out_by_access_count=retrieval.filtered_out_by_access_count,
                processing_time_ms=elapsed_ms,
                received_at=received_at,
                completed_at=_utc_now_iso(),
            )

        # Stage 2: Augmentation (delimit untrusted ticket & retrieved historical evidence)
        messages = self._prompt.format_messages(
            category=classification.category.value,
            subcategory=classification.subcategory,
            priority=classification.priority.value,
            cls_confidence=classification.confidence,
            cls_reason=sanitize_untrusted_text(
                classification.rationale or "Classified against taxonomy.", 500
            ),
            ticket_block=wrap_untrusted_ticket(ticket),
            evidence_block=format_candidates_for_augmentation(relevant_candidates),
        )

        # Stage 3: Generation + Programmatic Grounding Validation
        llm_called = False
        limitations: list[str] = []
        draft = GeneratedRecommendationDraft()

        if self._structured_llm is None and not self._settings.has_groq_api_key():
            limitations.append(
                "GROQ_API_KEY is not configured; manual analyst review required."
            )
        else:
            llm_called = True
            try:
                raw_output = self._invoke_with_retry(messages)
                if raw_output is None:
                    limitations.append("LLM returned empty output; escalated for human review.")
                else:
                    parsed = (
                        raw_output
                        if isinstance(raw_output, RagStructuredLLMOutput)
                        else RagStructuredLLMOutput.model_validate(raw_output)
                    )
                    limitations.extend(
                        item.strip() for item in parsed.limitations if item and item.strip()
                    )
                    draft = GeneratedRecommendationDraft(
                        recommendations=parsed.recommendations,
                        clarification_questions=parsed.clarification_questions,
                        evidence_conflict_detected=parsed.evidence_conflict_detected,
                        conflict_summary=parsed.conflict_summary,
                    )
            except (ValidationError, ValueError, TypeError) as exc:
                logger.warning(
                    "Malformed RAG LLM output for ticket_id=%s (%s)",
                    ticket.ticket_id,
                    type(exc).__name__,
                )
                limitations.append(
                    f"Malformed structured output from LLM ({type(exc).__name__}); escalated."
                )
            except Exception as exc:
                logger.warning(
                    "RAG LLM provider error for ticket_id=%s (%s)",
                    ticket.ticket_id,
                    type(exc).__name__,
                )
                limitations.append(
                    f"LLM provider error ({type(exc).__name__}); manual analyst review required."
                )

        recommendations, assessment = validate_and_assess(
            classification=classification,
            retrieved_docs=all_retrieved_docs,
            draft=draft,
            settings=self._settings,
            ticket=ticket,
            access_context=effective_acl,
        )

        # Normalize unique recommendation IDs & oversight invariant
        for idx, rec in enumerate(recommendations, start=1):
            rec.rank = idx
            rec.recommendation_id = f"REC-{idx:03d}"
            rec.requires_analyst_oversight = True

        if not recommendations and not limitations:
            limitations.append(
                "No generated recommendation passed programmatic source/excerpt verification."
            )

        escalation_reason = assessment.escalation_reason
        provider_notes = [
            note
            for note in (classification.rationale, *limitations)
            if any(
                kw in note.lower()
                for kw in ("provider error", "ratelimit", "malformed", "not configured")
            )
        ]
        if assessment.requires_human_review and provider_notes:
            extra_note = " ".join(dict.fromkeys(provider_notes))
            escalation_reason = (
                f"{escalation_reason} {extra_note}".strip()
                if escalation_reason
                else extra_note
            )

        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return RagPipelineResult(
            ticket_id=ticket.ticket_id,
            classification=classification,
            similar_tickets=similar_tickets,
            recommendations=recommendations,
            recommendation_confidence=assessment.overall_confidence,
            requires_human_review=assessment.requires_human_review,
            fallback_triggered=assessment.fallback_triggered,
            recommendation_status=assessment.recommendation_status,
            escalation_reason=escalation_reason,
            escalation_path=assessment.escalation_path,
            missing_information=assessment.clarification_questions,
            limitations=list(dict.fromkeys(limitations)),
            llm_called=llm_called,
            retrieved_count=len(retrieval.matches),
            filtered_out_by_access_count=retrieval.filtered_out_by_access_count,
            processing_time_ms=elapsed_ms,
            received_at=received_at,
            completed_at=_utc_now_iso(),
        )
