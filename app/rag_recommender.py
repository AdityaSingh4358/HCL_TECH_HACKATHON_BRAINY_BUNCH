"""FR-03 & FR-04 grounded RAG resolution recommender using LangChain and Groq."""

from __future__ import annotations

import logging
from typing import Any, Protocol, Sequence

from langchain_core.prompts import ChatPromptTemplate

from app.config import Settings
from app.schemas import (
    ClassificationResult,
    GeneratedRecommendationDraft,
    RetrievedDocument,
    TicketInput,
)
from app.security import (
    UNTRUSTED_SYSTEM_GUARD,
    wrap_retrieved_evidence,
    wrap_untrusted_ticket,
)

logger = logging.getLogger(__name__)


class RecommenderProtocol(Protocol):
    """Interface for grounded RAG resolution recommenders."""

    def recommend(
        self,
        ticket: TicketInput,
        classification: ClassificationResult,
        retrieved_docs: Sequence[RetrievedDocument],
    ) -> GeneratedRecommendationDraft:
        """Generate grounded resolution recommendations from retrieved evidence."""
        ...


_RAG_SYSTEM_PROMPT = (
    "You are ResolveIQ, an enterprise IT support resolution assistant.\n"
    f"{UNTRUSTED_SYSTEM_GUARD}\n\n"
    "STRICT GROUNDING RULES:\n"
    "1. Recommend 1 to 3 likely resolution paths for a human support analyst to review.\n"
    "2. Base every recommendation ONLY on the cases/articles in <retrieved_evidence>.\n"
    "3. Every recommendation MUST include `evidence` items with the exact `source_ticket_id` "
    "and `source_type` from <retrieved_evidence>, a short verbatim `excerpt`, and a `reason`.\n"
    "4. Never fabricate source ticket IDs or unsupported steps. Never suggest "
    "automatic ticket closure or unverified privileged changes.\n"
    "5. If retrieved cases disagree or suggest conflicting fixes, set "
    "`evidence_conflict_detected=true` and summarize the conflict.\n"
    "6. If key diagnostic details are missing from the ticket, list concise `clarification_questions`."
)


class GroqRagRecommender:
    """Constructs grounded LangChain RAG prompts and invokes Groq for resolution paths."""

    def __init__(self, settings: Settings, structured_llm: Any | None = None) -> None:
        self._settings = settings
        self._structured_llm = structured_llm
        self._prompt = ChatPromptTemplate.from_messages(
            [
                ("system", _RAG_SYSTEM_PROMPT),
                (
                    "human",
                    "Predicted Classification: {category} / {subcategory} ({priority}, "
                    "confidence={confidence:.2f})\n\n"
                    "Incoming Ticket:\n{ticket_block}\n\n"
                    "Retrieved Historical Evidence:\n{evidence_block}",
                ),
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
            self._structured_llm = llm.with_structured_output(GeneratedRecommendationDraft)
        return self._structured_llm

    def recommend(
        self,
        ticket: TicketInput,
        classification: ClassificationResult,
        retrieved_docs: Sequence[RetrievedDocument],
    ) -> GeneratedRecommendationDraft:
        """Generate resolution recommendations grounded in retrieved_docs."""
        if not retrieved_docs:
            return GeneratedRecommendationDraft(
                recommendations=[],
                clarification_questions=[
                    "What exact error message or code does the user observe?",
                    "Which application version, environment, and recent changes apply?",
                ],
                evidence_conflict_detected=False,
            )

        try:
            messages = self._prompt.format_messages(
                category=classification.category.value,
                subcategory=classification.subcategory,
                priority=classification.priority.value,
                confidence=classification.confidence,
                ticket_block=wrap_untrusted_ticket(ticket),
                evidence_block=wrap_retrieved_evidence(retrieved_docs),
            )
            result = self._get_structured_llm().invoke(messages)
            if not isinstance(result, GeneratedRecommendationDraft):
                result = GeneratedRecommendationDraft.model_validate(result)

            # Enforce deterministic recommendation IDs and analyst-oversight invariant
            for idx, rec in enumerate(result.recommendations, start=1):
                rec.rank = idx
                rec.recommendation_id = f"REC-{idx:03d}"
                rec.requires_analyst_oversight = True
            return result
        except Exception as exc:
            logger.warning(
                "RAG recommendation generation failed for ticket_id=%s (%s)",
                ticket.ticket_id,
                type(exc).__name__,
            )
            return GeneratedRecommendationDraft(
                recommendations=[],
                clarification_questions=[
                    "Automated synthesis encountered an error; please review similar tickets manually."
                ],
                evidence_conflict_detected=False,
            )
