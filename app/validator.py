"""FR-04 / FR-05 validation facade delegating to evidence_validator.py and confidence.py."""

from __future__ import annotations

from typing import Sequence

from app.confidence import evaluate_confidence_and_fallback
from app.config import Settings
from app.evidence_validator import validate_evidence
from app.schemas import (
    AccessContext,
    ClassificationResult,
    ConfidenceAssessment,
    GeneratedRecommendationDraft,
    ResolutionRecommendation,
    RetrievedDocument,
    TicketInput,
)


def validate_and_assess(
    classification: ClassificationResult,
    retrieved_docs: Sequence[RetrievedDocument],
    draft: GeneratedRecommendationDraft,
    settings: Settings,
    ticket: TicketInput | None = None,
    access_context: AccessContext | None = None,
) -> tuple[list[ResolutionRecommendation], ConfidenceAssessment]:
    """Validate citations against retrieved docs and evaluate FR-05 confidence/fallback."""
    validation = validate_evidence(
        retrieved_docs=retrieved_docs,
        draft=draft,
        settings=settings,
        access_context=access_context,
    )
    final_recs, assessment, _breakdown = evaluate_confidence_and_fallback(
        classification=classification,
        validation=validation,
        settings=settings,
        ticket=ticket,
        clarification_questions=draft.clarification_questions,
    )
    return final_recs, assessment
