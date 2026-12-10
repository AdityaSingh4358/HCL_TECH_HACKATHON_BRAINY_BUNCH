"""Tests for evidence verification and FR-05 confidence/fallback handling."""

from app.config import Settings
from app.schemas import (
    ClassificationResult,
    EvidenceItem,
    GeneratedRecommendationDraft,
    ResolutionRecommendation,
    RetrievedDocument,
)
from app.taxonomy import TicketCategory, TicketPriority
from app.validator import validate_and_assess


def _classification(conf: float = 0.92) -> ClassificationResult:
    return ClassificationResult(
        category=TicketCategory.NETWORK,
        subcategory="VPN",
        priority=TicketPriority.MEDIUM,
        confidence=conf,
        rationale="VPN Error 809",
    )


def _retrieved_doc() -> RetrievedDocument:
    return RetrievedDocument(
        source_id="HIST-045",
        source_type="historical_ticket",
        title="VPN connection failure",
        document_text="VPN stopped working after Windows update with Error 809.",
        resolution_text="Corrected VPN adapter settings and re-enabled IKEv2.",
        similarity_score=0.94,
    )


def test_validator_strips_hallucinated_evidence_and_triggers_escalation() -> None:
    settings = Settings(_env_file=None)
    draft = GeneratedRecommendationDraft(
        recommendations=[
            ResolutionRecommendation(
                recommendation_id="REC-001",
                rank=1,
                title="Fabricated fix",
                summary="Use fake ticket",
                steps=["Step 1"],
                confidence=0.90,
                evidence=[
                    EvidenceItem(
                        source_ticket_id="HIST-FAKE-999",
                        excerpt="Completely invented resolution text.",
                        reason="Invented",
                    )
                ],
            )
        ]
    )

    recs, assessment = validate_and_assess(_classification(), [_retrieved_doc()], draft, settings)
    assert recs == []
    assert assessment.fallback_triggered is True
    assert assessment.requires_human_review is True
    assert assessment.recommendation_status == "escalate"
    assert "evidence" in (assessment.escalation_reason or "").lower()


def test_validator_passes_verified_grounded_recommendation() -> None:
    settings = Settings(_env_file=None)
    draft = GeneratedRecommendationDraft(
        recommendations=[
            ResolutionRecommendation(
                recommendation_id="REC-001",
                rank=1,
                title="Inspect VPN adapter",
                summary="Verify VPN adapter configuration.",
                steps=["Inspect VPN adapter configuration"],
                confidence=0.89,
                evidence=[
                    EvidenceItem(
                        source_ticket_id="HIST-045",
                        excerpt="Corrected VPN adapter settings",
                        reason="Matching symptoms and environment",
                        source_type="knowledge_article",  # normalized to actual source_type
                    )
                ],
            )
        ]
    )

    recs, assessment = validate_and_assess(_classification(), [_retrieved_doc()], draft, settings)
    assert len(recs) == 1
    assert recs[0].recommendation_id == "REC-001"
    assert recs[0].evidence[0].source_type == "historical_ticket"
    assert recs[0].requires_analyst_oversight is True
    assert assessment.fallback_triggered is False
    assert assessment.requires_human_review is False
    assert assessment.recommendation_status == "grounded_recommendation"
    assert assessment.overall_confidence >= 0.85


def test_validator_flags_conflicting_evidence_for_escalation() -> None:
    settings = Settings(_env_file=None)
    draft = GeneratedRecommendationDraft(
        recommendations=[
            ResolutionRecommendation(
                recommendation_id="REC-001",
                rank=1,
                title="Inspect adapter",
                summary="Option A",
                steps=["Inspect VPN adapter configuration"],
                confidence=0.80,
                evidence=[
                    EvidenceItem(
                        source_ticket_id="HIST-045",
                        excerpt="Corrected VPN adapter settings",
                        reason="Matches symptom",
                    )
                ],
            )
        ],
        evidence_conflict_detected=True,
        conflict_summary="One case recommends adapter reset while another requires firewall policy change.",
    )

    recs, assessment = validate_and_assess(_classification(), [_retrieved_doc()], draft, settings)
    assert recs == []
    assert assessment.fallback_triggered is True
    assert assessment.requires_human_review is True
    assert assessment.recommendation_status == "escalate"
    assert "Contradictory evidence" in (assessment.escalation_reason or "")
