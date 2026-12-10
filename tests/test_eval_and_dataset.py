"""Tests validating the synthetic dataset and evaluation script metrics."""

from pathlib import Path
from typing import Sequence
from uuid import uuid4

import chromadb

from app.config import Settings
from app.pipeline import ResolveIQPipeline
from app.schemas import (
    ClassificationResult,
    EvidenceItem,
    GeneratedRecommendationDraft,
    ResolutionRecommendation,
    RetrievedDocument,
    TicketInput,
)
from app.taxonomy import TicketCategory, TicketPriority
from app.vector_store import ChromaVectorStore
from eval.run_evaluation import evaluate_full_pipeline, evaluate_retrieval_only, load_dataset


class KeywordEmbedder:
    """Deterministic multi-topic embedder for offline dataset & eval tests."""

    TOPICS = ("vpn", "809", "691", "502", "invoice", "dns", "wi-fi", "okta", "mfa", "ssh", "bastion", "docker")

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def _vec(self, text: str) -> list[float]:
        lowered = text.lower()
        return [1.0 if kw in lowered else 0.05 for kw in self.TOPICS]


class DeterministicTestClassifier:
    def classify(self, ticket: TicketInput) -> ClassificationResult:
        text = f"{ticket.title} {ticket.description}".lower()
        if "broken with my computer" in text:
            return ClassificationResult(
                category=TicketCategory.OTHER,
                subcategory="Other",
                priority=TicketPriority.MEDIUM,
                confidence=0.35,
                rationale="Insufficient diagnostic details.",
            )
        if "dns" in text or "ssh" in text or "vpn" in text:
            return ClassificationResult(
                category=TicketCategory.NETWORK,
                subcategory="VPN" if ("vpn" in text or "ssh" in text) else "DNS / Firewall",
                priority=TicketPriority.MEDIUM,
                confidence=0.90,
                rationale="Network/VPN symptom detected.",
            )
        if "502" in text or "invoice" in text:
            return ClassificationResult(
                category=TicketCategory.SOFTWARE,
                subcategory="Performance",
                priority=TicketPriority.HIGH,
                confidence=0.90,
                rationale="Application HTTP 502 detected.",
            )
        return ClassificationResult(
            category=TicketCategory.ACCESS_MANAGEMENT,
            subcategory="MFA",
            priority=TicketPriority.MEDIUM,
            confidence=0.91,
            rationale="Identity/MFA symptom detected.",
        )


class DeterministicTestRecommender:
    def recommend(
        self,
        ticket: TicketInput,
        classification: ClassificationResult,
        retrieved_docs: Sequence[RetrievedDocument],
    ) -> GeneratedRecommendationDraft:
        if not retrieved_docs or classification.confidence < 0.65:
            return GeneratedRecommendationDraft()
        top_doc = retrieved_docs[0]
        return GeneratedRecommendationDraft(
            recommendations=[
                ResolutionRecommendation(
                    recommendation_id="REC-001",
                    rank=1,
                    title=f"Apply verified fix from {top_doc.source_id}",
                    summary=top_doc.resolution_text,
                    steps=[top_doc.resolution_text],
                    confidence=0.88,
                    evidence=[
                        EvidenceItem(
                            source_ticket_id=top_doc.source_id,
                            excerpt=top_doc.resolution_text[:120],
                            reason="Retrieved top matching case.",
                            source_type=top_doc.source_type,
                        )
                    ],
                )
            ]
        )


def test_synthetic_dataset_loads_and_flags_synthetic_provenance() -> None:
    dataset_name, kb_docs, eval_cases = load_dataset(Path("data/sample_tickets.json"))
    assert "Synthetic" in dataset_name
    assert len(kb_docs) >= 8
    assert all(doc.is_synthetic for doc in kb_docs)
    assert len(eval_cases) >= 5
    assert any(case.expect_fallback for case in eval_cases)


def test_evaluate_retrieval_and_full_pipeline_metrics() -> None:
    dataset_name, kb_docs, eval_cases = load_dataset(Path("data/sample_tickets.json"))
    settings = Settings(_env_file=None)
    embedder = KeywordEmbedder()

    retrieval_report = evaluate_retrieval_only(
        dataset_name=dataset_name,
        kb_docs=kb_docs,
        eval_cases=eval_cases,
        embedder=embedder,
        settings=settings,
    )
    assert retrieval_report.acl_leak_count == 0
    assert retrieval_report.recall_at_3 == 1.0
    assert len(retrieval_report.worked_examples) == 3

    store = ChromaVectorStore(
        embedder=embedder,
        collection_name=f"eval_full_{uuid4().hex}",
        client=chromadb.EphemeralClient(),
    )
    pipeline = ResolveIQPipeline(
        settings=settings,
        embedder=embedder,
        vector_store=store,
        classifier=DeterministicTestClassifier(),
        recommender=DeterministicTestRecommender(),
    )
    full_report = evaluate_full_pipeline(dataset_name, kb_docs, eval_cases, pipeline)
    assert full_report.acl_leak_count == 0
    assert full_report.citation_validity_rate == 1.0
    assert full_report.fallback_accuracy == 1.0
    assert full_report.classification_accuracy is not None
    assert full_report.classification_accuracy >= 0.80
