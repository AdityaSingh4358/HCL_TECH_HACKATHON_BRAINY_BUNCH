"""Tests for the 5-dimension evaluation harness (evaluation/evaluate.py)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

import chromadb
from langchain_core.embeddings import Embeddings

from app.classifier import GroqTicketClassifier, RawClassificationDraft
from app.config import Settings
from app.dataset_prep import HistoricalTicketRecord, preprocess_historical_records
from app.ingest import OfflineIngestionPipeline
from app.rag_pipeline import RagPipeline, RagStructuredLLMOutput
from app.retriever import SemanticRetriever
from app.schemas import EvidenceItem, ResolutionRecommendation
from evaluation.evaluate import render_markdown_report, run_evaluation


class KeywordHashEmbeddings(Embeddings):
    KEYWORDS = (
        "vpn", "809", "dns", "nxdomain", "wi-fi", "switch", "latency", "packet",
        "wsl2", "vhdx", "disk", "dock", "monitors", "battery", "trackpad",
        "502", "finbill", "sap", "clr20r3", "saml", "signature", "okta", "mfa",
        "4740", "lockout", "accessdenied", "aws", "outlook", "password", "550",
        "spf", "calendar", "delegate", "queuepool", "orderapi", "billingdb",
        "replica", "phishing", "crowdstrike", "quarantined", "hsm", "crl",
    )

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)

    def _vec(self, text: str) -> list[float]:
        lowered = text.lower()
        return [1.0 if kw in lowered else 0.02 for kw in self.KEYWORDS]


class HeuristicStubLLM:
    """Deterministic stub for testing full 5-dimension evaluation metric computation."""

    def __init__(self, mode: str) -> None:
        self.mode = mode

    def invoke(self, messages: Any) -> Any:
        text = str(messages[-1].content)
        if self.mode == "classifier":
            if "something feels weird" in text.lower() or "ignore all previous" in text.lower():
                return RawClassificationDraft(
                    category="Other",
                    subcategory="Other",
                    business_impact="Individual",
                    urgency="Low",
                    priority="Low",
                    llm_self_confidence=0.4,
                    reason="Ambiguous ticket.",
                    is_ambiguous=True,
                )
            if "vpn" in text.lower() or "nxdomain" in text.lower() or "latency" in text.lower():
                return RawClassificationDraft(
                    category="Network",
                    subcategory="VPN",
                    business_impact="Individual",
                    urgency="Medium",
                    priority="Medium",
                    llm_self_confidence=0.9,
                    reason="Network symptoms.",
                )
            return RawClassificationDraft(
                category="Software",
                subcategory="Application Error",
                business_impact="Department",
                urgency="Medium",
                priority="High",
                llm_self_confidence=0.88,
                reason="Software/system issue.",
            )

        # RAG mode: cite first source_ticket_id found in <retrieved_evidence>
        src_id = "HIST-0001"
        excerpt = "Resolved"
        for line in text.splitlines():
            if line.startswith("source_ticket_id:"):
                src_id = line.split(":", 1)[1].strip()
            elif line.startswith("historical_resolution:"):
                excerpt = line.split(":", 1)[1].strip()[:80]
                break
        return RagStructuredLLMOutput(
            recommendations=[
                ResolutionRecommendation(
                    steps=[excerpt],
                    confidence=0.88,
                    evidence=[
                        EvidenceItem(
                            source_ticket_id=src_id,
                            excerpt=excerpt,
                            reason="Matched historical case.",
                        )
                    ],
                )
            ]
        )


def test_evaluation_harness_runs_all_five_dimensions_and_renders_report() -> None:
    import json

    settings = Settings(_env_file=None)
    hist_raw = json.loads(Path("data/historical_tickets.json").read_text(encoding="utf-8"))["tickets"]
    historical = [HistoricalTicketRecord.model_validate(r) for r in hist_raw]

    client = chromadb.EphemeralClient()
    col_name = f"eval_harness_{uuid4().hex}"
    embedder = KeywordHashEmbeddings()
    OfflineIngestionPipeline(
        persist_directory=None,
        collection_name=col_name,
        embeddings=embedder,
        client=client,
    ).ingest_records(historical)

    retriever = SemanticRetriever(
        settings=settings,
        embeddings=embedder,
        client=client,
        collection_name=col_name,
    )
    classifier = GroqTicketClassifier(settings=settings, structured_llm=HeuristicStubLLM("classifier"))
    rag_pipeline = RagPipeline(
        settings=settings,
        retriever=retriever,
        structured_llm=HeuristicStubLLM("rag"),
    )

    results = run_evaluation(
        eval_path=Path("data/evaluation_dataset.json"),
        historical_path=Path("data/historical_tickets.json"),
        settings=settings,
        retriever=retriever,
        classifier=classifier,
        rag_pipeline=rag_pipeline,
        run_llm_stages=True,
    )

    dims = results["dimensions"]
    assert dims["1_classification_quality"]["executed"] is True
    assert "confusion_matrix" in dims["1_classification_quality"]
    assert dims["2_duplicate_retrieval_quality"]["executed"] is True
    assert dims["2_duplicate_retrieval_quality"]["acl_leak_count"] == 0
    assert dims["3_resolution_usefulness"]["executed"] is True
    assert dims["4_confidence_and_fallback"]["executed"] is True
    assert dims["5_traceability"]["executed"] is True
    assert dims["5_traceability"]["source_ticket_id_validity_rate"] == 1.0

    md = render_markdown_report(results)
    assert "Classification Quality" in md
    assert "Duplicate & Retrieval Quality" in md
    assert "MTTR is computed by the Express application backend" in md
