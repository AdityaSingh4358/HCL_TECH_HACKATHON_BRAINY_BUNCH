"""Tests for GroqRagRecommender."""

from typing import Any

from app.config import Settings
from app.rag_recommender import GroqRagRecommender
from app.schemas import (
    ClassificationResult,
    EvidenceItem,
    GeneratedRecommendationDraft,
    ResolutionRecommendation,
    RetrievedDocument,
    TicketInput,
)
from app.taxonomy import TicketCategory, TicketPriority


class FakeStructuredRagLLM:
    def __init__(self, response: GeneratedRecommendationDraft | Exception) -> None:
        self.response = response
        self.calls = 0
        self.last_messages: Any = None

    def invoke(self, messages: Any) -> GeneratedRecommendationDraft:
        self.calls += 1
        self.last_messages = messages
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _sample_ticket() -> TicketInput:
    return TicketInput(
        ticket_id="TKT-001",
        title="VPN not connecting",
        description="VPN stopped working after Windows update with Error 809",
    )


def _sample_classification() -> ClassificationResult:
    return ClassificationResult(
        category=TicketCategory.NETWORK,
        subcategory="VPN",
        priority=TicketPriority.MEDIUM,
        confidence=0.92,
        rationale="VPN Error 809 after Windows update.",
    )


def test_rag_recommender_skips_llm_when_no_evidence_retrieved() -> None:
    fake_llm = FakeStructuredRagLLM(GeneratedRecommendationDraft())
    recommender = GroqRagRecommender(settings=Settings(_env_file=None), structured_llm=fake_llm)

    draft = recommender.recommend(_sample_ticket(), _sample_classification(), [])
    assert fake_llm.calls == 0
    assert draft.recommendations == []
    assert len(draft.clarification_questions) >= 1


def test_rag_recommender_formats_evidence_and_enforces_oversight() -> None:
    fake_draft = GeneratedRecommendationDraft(
        recommendations=[
            ResolutionRecommendation(
                recommendation_id="custom",
                rank=5,
                title="Inspect VPN adapter",
                summary="Check VPN adapter configuration.",
                steps=["Inspect VPN adapter configuration"],
                confidence=0.89,
                evidence=[
                    EvidenceItem(
                        source_ticket_id="HIST-045",
                        excerpt="Corrected VPN adapter settings",
                        reason="Matching symptoms and environment",
                    )
                ],
                requires_analyst_oversight=False,
            )
        ]
    )
    fake_llm = FakeStructuredRagLLM(fake_draft)
    recommender = GroqRagRecommender(settings=Settings(_env_file=None), structured_llm=fake_llm)
    docs = [
        RetrievedDocument(
            source_id="HIST-045",
            source_type="historical_ticket",
            title="VPN connection failure",
            document_text="Error 809 after Windows update",
            resolution_text="Corrected VPN adapter settings.",
            similarity_score=0.94,
        )
    ]

    result = recommender.recommend(_sample_ticket(), _sample_classification(), docs)
    assert fake_llm.calls == 1
    assert len(result.recommendations) == 1
    assert result.recommendations[0].rank == 1
    assert result.recommendations[0].recommendation_id == "REC-001"
    assert result.recommendations[0].requires_analyst_oversight is True
    assert "<retrieved_evidence>" in fake_llm.last_messages[1].content
    assert "HIST-045" in fake_llm.last_messages[1].content


def test_rag_recommender_handles_llm_error_gracefully() -> None:
    fake_llm = FakeStructuredRagLLM(RuntimeError("Groq unavailable"))
    recommender = GroqRagRecommender(settings=Settings(_env_file=None), structured_llm=fake_llm)
    docs = [
        RetrievedDocument(
            source_id="HIST-045",
            source_type="historical_ticket",
            title="VPN connection failure",
            document_text="Error 809",
            resolution_text="Corrected VPN adapter settings",
            similarity_score=0.94,
        )
    ]
    result = recommender.recommend(_sample_ticket(), _sample_classification(), docs)
    assert result.recommendations == []
