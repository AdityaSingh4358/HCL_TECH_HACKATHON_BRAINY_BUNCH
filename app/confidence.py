"""FR-05 separate confidence heuristics and human-escalation fallback logic.

Note: Confidence values produced here are deterministic heuristic scores in [0.0, 1.0]
designed for triage thresholding and human-review routing. They MUST NOT be treated
as statistically calibrated probabilities without empirical calibration on labelled data.
"""

from __future__ import annotations

from typing import Sequence

from pydantic import BaseModel, Field

from app.config import Settings
from app.evidence_validator import EvidenceValidationResult
from app.schemas import (
    ClassificationResult,
    ConfidenceAssessment,
    ResolutionRecommendation,
    RetrievedDocument,
    TicketInput,
)
from app.taxonomy import TicketCategory

_ESCALATION_QUEUE_MAP: dict[TicketCategory, str] = {
    TicketCategory.NETWORK: "Route to Network & Infrastructure Operations (NOC)",
    TicketCategory.HARDWARE: "Route to Field / Desktop Engineering Queue",
    TicketCategory.SOFTWARE: "Route to L2 Application & Software Support Queue",
    TicketCategory.ACCESS_MANAGEMENT: "Route to Identity & Access Management (IAM) L2 Queue",
    TicketCategory.EMAIL: "Route to Messaging & Collaboration Engineering Queue",
    TicketCategory.DATABASE: "Route to Database Administration (DBA) On-Call Queue",
    TicketCategory.SECURITY: "Route to Security Operations Center (SOC) Queue",
    TicketCategory.OTHER: "Route to Service Desk Triage Lead",
}


class ConfidenceBreakdown(BaseModel):
    """Separate heuristic confidence components for classification, retrieval, and recommendation."""

    classification_confidence: float = Field(..., ge=0.0, le=1.0)
    retrieval_similarity: float = Field(..., ge=0.0, le=1.0)
    recommendation_confidence: float = Field(..., ge=0.0, le=1.0)
    overall_confidence: float = Field(..., ge=0.0, le=1.0)
    metadata_consistency_score: float = Field(..., ge=0.0, le=1.0)
    supporting_evidence_score: float = Field(..., ge=0.0, le=1.0)
    is_calibrated_probability: bool = False


def _compute_metadata_consistency(
    ticket: TicketInput | None,
    cited_docs: Sequence[RetrievedDocument],
) -> float:
    """Measure agreement on application, affected_service, and environment."""
    if ticket is None or not cited_docs:
        return 0.75 if cited_docs else 0.0

    best_ratio = 0.0
    for doc in cited_docs:
        checks = 0
        matches = 0
        if ticket.application and doc.application:
            checks += 1
            if ticket.application.strip().lower() == doc.application.strip().lower():
                matches += 1
        if ticket.affected_service and doc.affected_service:
            checks += 1
            if ticket.affected_service.strip().lower() == doc.affected_service.strip().lower():
                matches += 1
        if ticket.environment and doc.environment:
            checks += 1
            if ticket.environment.strip().lower() == doc.environment.strip().lower():
                matches += 1
        ratio = (matches / checks) if checks > 0 else 0.75
        best_ratio = max(best_ratio, ratio)
    return round(best_ratio, 4)


def compute_confidence_breakdown(
    classification: ClassificationResult,
    validation: EvidenceValidationResult,
    ticket: TicketInput | None = None,
) -> ConfidenceBreakdown:
    """Compute separate classification, retrieval, and recommendation heuristic scores.

    Recommendation confidence heuristic (when >=1 valid recommendation exists):
      0.40 * top_cited_similarity
    + 0.20 * metadata_consistency_score
    + 0.25 * supporting_evidence_score
    + 0.15 * bounded_llm_recommendation_confidence
    Capped at <= 0.35 if contradictions are detected; 0.0 if insufficient/no valid recs.
    """
    cls_conf = round(max(0.0, min(1.0, float(classification.confidence))), 4)
    top_retrieval_sim = round(
        max((doc.similarity_score for doc in validation.authorized_docs), default=0.0),
        4,
    )

    valid_recs = validation.valid_recommendations
    if not valid_recs or validation.insufficient_evidence:
        rec_conf = 0.0
        meta_score = 0.0
        evidence_score = 0.0
        overall_conf = round(min(cls_conf, top_retrieval_sim) * 0.4, 4)
    else:
        docs_by_id = {doc.source_id: doc for doc in validation.authorized_docs}
        cited_docs = [
            docs_by_id[ev.source_ticket_id]
            for rec in valid_recs
            for ev in rec.evidence
            if ev.source_ticket_id in docs_by_id
        ]
        top_cited_sim = max((d.similarity_score for d in cited_docs), default=top_retrieval_sim)
        meta_score = _compute_metadata_consistency(ticket, cited_docs)

        total_citations = sum(len(rec.evidence) for rec in valid_recs)
        evidence_score = round(min(1.0, total_citations / max(len(valid_recs), 1)), 4)

        top_llm_rec = max(0.0, min(1.0, max((r.confidence for r in valid_recs), default=0.0)))
        rec_conf = (
            0.40 * top_cited_sim
            + 0.20 * meta_score
            + 0.25 * evidence_score
            + 0.15 * top_llm_rec
        )
        if validation.contradiction_detected:
            rec_conf = min(rec_conf, 0.35)
        rec_conf = round(max(0.0, min(1.0, rec_conf)), 4)

        overall_conf = round(
            0.25 * cls_conf + 0.35 * top_retrieval_sim + 0.40 * rec_conf,
            4,
        )

    return ConfidenceBreakdown(
        classification_confidence=cls_conf,
        retrieval_similarity=top_retrieval_sim,
        recommendation_confidence=rec_conf,
        overall_confidence=overall_conf,
        metadata_consistency_score=meta_score,
        supporting_evidence_score=evidence_score,
        is_calibrated_probability=False,
    )


def evaluate_confidence_and_fallback(
    classification: ClassificationResult,
    validation: EvidenceValidationResult,
    settings: Settings,
    ticket: TicketInput | None = None,
    clarification_questions: Sequence[str] = (),
) -> tuple[list[ResolutionRecommendation], ConfidenceAssessment, ConfidenceBreakdown]:
    """Apply FR-05 thresholds, suppress unsupported recs, and build escalation assessment."""
    breakdown = compute_confidence_breakdown(
        classification=classification,
        validation=validation,
        ticket=ticket,
    )

    reasons: list[str] = []
    if validation.insufficient_evidence and validation.insufficient_reason:
        reasons.append(validation.insufficient_reason)
    elif breakdown.retrieval_similarity < settings.retrieval_similarity_threshold:
        reasons.append(
            f"Top retrieval similarity ({breakdown.retrieval_similarity:.2f}) is below threshold "
            f"({settings.retrieval_similarity_threshold:.2f})."
        )

    if breakdown.classification_confidence < settings.classification_confidence_threshold:
        reasons.append(
            f"Classification confidence ({breakdown.classification_confidence:.2f}) is below threshold "
            f"({settings.classification_confidence_threshold:.2f})."
        )

    if validation.contradiction_detected:
        reasons.append(
            f"Contradictory evidence detected: {validation.contradiction_reason or 'Conflicting historical resolutions.'}"
        )

    if validation.rejected_unauthorized_ids:
        reasons.append("Unauthorized source references were rejected.")

    if not validation.valid_recommendations:
        reasons.append("No recommendation passed programmatic evidence and grounding checks.")
        if validation.rejected_fabricated_ids or validation.rejected_inaccurate_excerpts:
            reasons.append("Fabricated or inaccurate evidence citations were rejected.")
        if validation.rejected_irrelevant_ids:
            reasons.append("Citations to below-threshold irrelevant sources were rejected.")
    elif breakdown.recommendation_confidence < settings.recommendation_confidence_threshold:
        reasons.append(
            f"Recommendation confidence ({breakdown.recommendation_confidence:.2f}) is below threshold "
            f"({settings.recommendation_confidence_threshold:.2f})."
        )

    fallback_triggered = len(reasons) > 0
    cleaned_questions = list(dict.fromkeys(q.strip() for q in clarification_questions if q.strip()))

    if not fallback_triggered:
        # Even on high-confidence grounded results, every recommendation requires analyst oversight
        grounded_recs = [
            rec.model_copy(update={"requires_analyst_oversight": True})
            for rec in validation.valid_recommendations
        ]
        return (
            grounded_recs,
            ConfidenceAssessment(
                overall_confidence=breakdown.overall_confidence,
                recommendation_status="grounded_recommendation",
                requires_human_review=False,
                fallback_triggered=False,
                escalation_reason=None,
                escalation_path=None,
                clarification_questions=cleaned_questions,
            ),
            breakdown,
        )

    # Suppress unsupported recommendations when evidence is insufficient, contradictory, or severely weak
    suppress_recs = (
        validation.insufficient_evidence
        or validation.contradiction_detected
        or not validation.valid_recommendations
        or breakdown.overall_confidence < 0.45
    )
    final_recs = (
        []
        if suppress_recs
        else [
            rec.model_copy(update={"requires_analyst_oversight": True})
            for rec in validation.valid_recommendations
        ]
    )

    status = "escalate" if suppress_recs else "low_confidence_review"
    if status == "escalate" and not cleaned_questions:
        cleaned_questions = [
            "Please confirm exact error codes, logs, and recent system or account changes."
        ]

    escalation_path = _ESCALATION_QUEUE_MAP.get(
        classification.category,
        "Route to Service Desk Triage Lead",
    )

    return (
        final_recs,
        ConfidenceAssessment(
            overall_confidence=breakdown.overall_confidence,
            recommendation_status=status,
            requires_human_review=True,
            fallback_triggered=True,
            escalation_reason=" ".join(reasons),
            escalation_path=escalation_path,
            clarification_questions=cleaned_questions,
        ),
        breakdown,
    )
