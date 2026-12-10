"""Evaluation script for ResolveIQ (classification, retrieval, grounding, fallback, latency).

Usage:
    python -m eval.run_evaluation --dataset data/sample_tickets.json
    python -m eval.run_evaluation --dataset data/sample_tickets.json --live-llm
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import chromadb
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.duplicate_detector import rank_similar_documents
from app.embeddings import (
    EmbeddingProvider,
    SentenceTransformerEmbedder,
    build_ticket_embedding_text,
)
from app.pipeline import ResolveIQPipeline
from app.schemas import (
    AccessContext,
    AnalyzeTicketRequest,
    KnowledgeDocumentInput,
    SearchFilters,
    TicketInput,
)
from app.vector_store import ChromaVectorStore


class EvalTicketCase(BaseModel):
    """Single labeled synthetic evaluation case."""

    ticket: TicketInput
    access_scope: list[str] = Field(default_factory=lambda: ["public"])
    expected_category: str
    expected_priority: str
    expected_relevant_ids: list[str] = Field(default_factory=list)
    expected_duplicate_ids: list[str] = Field(default_factory=list)
    forbidden_ids: list[str] = Field(default_factory=list)
    expect_fallback: bool = False
    label_provenance: str = "synthetic_ground_truth"


class EvalReport(BaseModel):
    """Observed evaluation summary (never fabricated)."""

    dataset_name: str
    mode: str
    total_cases: int
    recall_at_1: float
    recall_at_3: float
    mrr: float
    acl_leak_count: int
    classification_accuracy: float | None = None
    citation_validity_rate: float | None = None
    fallback_accuracy: float | None = None
    mean_latency_ms: float
    p95_latency_ms: float
    observed_errors: list[str] = Field(default_factory=list)
    worked_examples: list[dict[str, Any]] = Field(default_factory=list)


def load_dataset(path: Path) -> tuple[str, list[KnowledgeDocumentInput], list[EvalTicketCase]]:
    """Load synthetic knowledge base and labeled evaluation cases from JSON."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    dataset_name = raw.get("dataset_metadata", {}).get("name", path.name)
    kb_docs = [KnowledgeDocumentInput.model_validate(item) for item in raw["knowledge_base"]]
    eval_cases = [EvalTicketCase.model_validate(item) for item in raw["evaluation_tickets"]]
    return dataset_name, kb_docs, eval_cases


def evaluate_retrieval_only(
    dataset_name: str,
    kb_docs: list[KnowledgeDocumentInput],
    eval_cases: list[EvalTicketCase],
    embedder: EmbeddingProvider,
    settings: Settings,
) -> EvalReport:
    """Measure real ChromaDB retrieval quality, ACL isolation, and latency offline."""
    store = ChromaVectorStore(
        embedder=embedder,
        collection_name=f"eval_{uuid4().hex}",
        client=chromadb.EphemeralClient(),
    )
    store.ingest_documents(kb_docs)

    hits_at_1 = 0
    hits_at_3 = 0
    reciprocal_ranks: list[float] = []
    relevant_total = 0
    acl_leaks = 0
    latencies_ms: list[float] = []
    observed_errors: list[str] = []
    worked_examples: list[dict[str, Any]] = []

    for case in eval_cases:
        start = time.perf_counter()
        query_text = build_ticket_embedding_text(case.ticket)
        outcome = store.retrieve_by_text(
            query_text=query_text,
            access_context=AccessContext(allowed_access_tiers=case.access_scope),
            filters=SearchFilters(top_k=5),
        )
        matches = rank_similar_documents(
            outcome.documents,
            ticket=case.ticket,
            duplicate_threshold=settings.duplicate_similarity_threshold,
        )
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        latencies_ms.append(elapsed_ms)

        returned_ids = [m.ticket_id for m in matches]
        for forbidden in case.forbidden_ids:
            if forbidden in returned_ids:
                acl_leaks += 1
                observed_errors.append(f"{case.ticket.ticket_id}: leaked forbidden {forbidden}")

        if case.expected_relevant_ids:
            relevant_total += 1
            expected = set(case.expected_relevant_ids)
            if returned_ids[:1] and returned_ids[0] in expected:
                hits_at_1 += 1
            if any(rid in expected for rid in returned_ids[:3]):
                hits_at_3 += 1
            rr = 0.0
            for rank_idx, rid in enumerate(returned_ids, start=1):
                if rid in expected:
                    rr = 1.0 / rank_idx
                    break
            reciprocal_ranks.append(rr)
            if rr < 1.0:
                observed_errors.append(
                    f"{case.ticket.ticket_id}: expected {case.expected_relevant_ids} at rank 1, got {returned_ids[:3]}"
                )

        if len(worked_examples) < 3 and matches:
            worked_examples.append(
                {
                    "ticket_id": case.ticket.ticket_id,
                    "title": case.ticket.title,
                    "top_matches": [m.model_dump() for m in matches[:2]],
                    "filtered_out_by_access_count": outcome.filtered_out_by_access_count,
                }
            )

    denom = max(relevant_total, 1)
    sorted_lat = sorted(latencies_ms)
    p95_idx = min(len(sorted_lat) - 1, int(0.95 * len(sorted_lat))) if sorted_lat else 0

    return EvalReport(
        dataset_name=dataset_name,
        mode="retrieval_only_offline",
        total_cases=len(eval_cases),
        recall_at_1=round(hits_at_1 / denom, 4),
        recall_at_3=round(hits_at_3 / denom, 4),
        mrr=round(sum(reciprocal_ranks) / denom, 4),
        acl_leak_count=acl_leaks,
        mean_latency_ms=round(statistics.mean(latencies_ms), 2) if latencies_ms else 0.0,
        p95_latency_ms=round(sorted_lat[p95_idx], 2) if sorted_lat else 0.0,
        observed_errors=observed_errors,
        worked_examples=worked_examples,
    )


def evaluate_full_pipeline(
    dataset_name: str,
    kb_docs: list[KnowledgeDocumentInput],
    eval_cases: list[EvalTicketCase],
    pipeline: ResolveIQPipeline,
) -> EvalReport:
    """Evaluate end-to-end pipeline (classification, retrieval, grounding, fallback)."""
    pipeline.vector_store.ingest_documents(kb_docs)

    hits_at_1 = 0
    hits_at_3 = 0
    reciprocal_ranks: list[float] = []
    relevant_total = 0
    acl_leaks = 0
    cls_correct = 0
    fallback_correct = 0
    total_citations = 0
    valid_citations = 0
    latencies_ms: list[float] = []
    observed_errors: list[str] = []
    worked_examples: list[dict[str, Any]] = []

    for case in eval_cases:
        resp = pipeline.analyze(
            AnalyzeTicketRequest(
                ticket_id=case.ticket.ticket_id,
                title=case.ticket.title,
                description=case.ticket.description,
                symptoms=case.ticket.symptoms,
                application=case.ticket.application,
                affected_service=case.ticket.affected_service,
                environment=case.ticket.environment,
                business_impact=case.ticket.business_impact,
                access_scope=case.access_scope,
                filters=SearchFilters(top_k=5),
            )
        )
        latencies_ms.append(float(resp.processing_time_ms))

        if resp.classification.category.value == case.expected_category:
            cls_correct += 1
        else:
            observed_errors.append(
                f"{case.ticket.ticket_id}: category={resp.classification.category.value} expected={case.expected_category}"
            )

        if resp.requires_human_review == case.expect_fallback:
            fallback_correct += 1
        else:
            observed_errors.append(
                f"{case.ticket.ticket_id}: requires_human_review={resp.requires_human_review} expected={case.expect_fallback}"
            )

        returned_ids = [m.ticket_id for m in resp.similar_tickets]
        for forbidden in case.forbidden_ids:
            if forbidden in returned_ids:
                acl_leaks += 1
                observed_errors.append(f"{case.ticket.ticket_id}: leaked forbidden {forbidden}")

        returned_set = set(returned_ids)
        for rec in resp.recommendations:
            for item in rec.evidence:
                total_citations += 1
                if item.source_ticket_id in returned_set:
                    valid_citations += 1

        if case.expected_relevant_ids:
            relevant_total += 1
            expected = set(case.expected_relevant_ids)
            if returned_ids[:1] and returned_ids[0] in expected:
                hits_at_1 += 1
            if any(rid in expected for rid in returned_ids[:3]):
                hits_at_3 += 1
            rr = 0.0
            for rank_idx, rid in enumerate(returned_ids, start=1):
                if rid in expected:
                    rr = 1.0 / rank_idx
                    break
            reciprocal_ranks.append(rr)

        if len(worked_examples) < 3:
            worked_examples.append(resp.model_dump())

    denom = max(relevant_total, 1)
    n_cases = max(len(eval_cases), 1)
    sorted_lat = sorted(latencies_ms)
    p95_idx = min(len(sorted_lat) - 1, int(0.95 * len(sorted_lat))) if sorted_lat else 0

    return EvalReport(
        dataset_name=dataset_name,
        mode="full_pipeline",
        total_cases=len(eval_cases),
        recall_at_1=round(hits_at_1 / denom, 4),
        recall_at_3=round(hits_at_3 / denom, 4),
        mrr=round(sum(reciprocal_ranks) / denom, 4),
        acl_leak_count=acl_leaks,
        classification_accuracy=round(cls_correct / n_cases, 4),
        citation_validity_rate=round(valid_citations / total_citations, 4)
        if total_citations
        else 1.0,
        fallback_accuracy=round(fallback_correct / n_cases, 4),
        mean_latency_ms=round(statistics.mean(latencies_ms), 2) if latencies_ms else 0.0,
        p95_latency_ms=round(sorted_lat[p95_idx], 2) if sorted_lat else 0.0,
        observed_errors=observed_errors,
        worked_examples=worked_examples,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ResolveIQ evaluation suite.")
    parser.add_argument("--dataset", type=Path, default=Path("data/sample_tickets.json"))
    parser.add_argument("--live-llm", action="store_true", help="Include live Groq LLM calls.")
    args = parser.parse_args()

    settings = get_settings()
    dataset_name, kb_docs, eval_cases = load_dataset(args.dataset)
    embedder = SentenceTransformerEmbedder(settings.embedding_model)

    if args.live_llm:
        if not settings.has_groq_api_key():
            raise SystemExit("GROQ_API_KEY is required when --live-llm is set.")
        store = ChromaVectorStore(
            embedder=embedder,
            collection_name=f"eval_live_{uuid4().hex}",
            client=chromadb.EphemeralClient(),
        )
        pipeline = ResolveIQPipeline(settings=settings, embedder=embedder, vector_store=store)
        report = evaluate_full_pipeline(dataset_name, kb_docs, eval_cases, pipeline)
    else:
        report = evaluate_retrieval_only(dataset_name, kb_docs, eval_cases, embedder, settings)

    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
