"""Reproducible 5-dimension AI evaluation harness for ResolveIQ.

Evaluates the separate labelled evaluation dataset (`data/evaluation_dataset.json`)
against the persistent historical ChromaDB index (`./chroma_db`), covering:
1. Classification quality (accuracy, precision, recall, F1, confusion matrix)
2. Duplicate retrieval quality (Precision@K, Recall@K, MRR, duplicate precision/recall)
3. Resolution usefulness (evidence alignment + analyst review rubric)
4. Confidence & fallback (escalation, unsupported rec rate, incorrect escalation rate)
5. Traceability (source ID validity, excerpt accuracy, supporting evidence relevance)
Plus average & p95 AI latency (distinct from Express backend MTTR).

Usage:
    python -m evaluation.evaluate
    python -m evaluation.evaluate --live-groq
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.classifier import ClassifierProtocol, GroqTicketClassifier
from app.config import Settings, get_settings
from app.dataset_prep import EvaluationTicketRecord, HistoricalTicketRecord, validate_dataset_separation
from app.evidence_validator import verify_excerpt_in_document
from app.ingest import get_langchain_embeddings
from app.rag_pipeline import RagPipeline
from app.retriever import SemanticRetriever
from app.schemas import RetrievedDocument, SearchFilters, TicketInput
from app.taxonomy import TicketCategory


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _compute_prf1(
    y_true: list[str],
    y_pred: list[str],
) -> dict[str, Any]:
    """Compute macro precision, recall, F1, per-class metrics, and confusion matrix."""
    labels = sorted(set(y_true) | set(y_pred))
    confusion: dict[str, dict[str, int]] = {
        actual: {pred: 0 for pred in labels} for actual in labels
    }
    for actual, pred in zip(y_true, y_pred):
        confusion[actual][pred] += 1

    per_class: dict[str, dict[str, float | int]] = {}
    precisions: list[float] = []
    recalls: list[float] = []
    f1s: list[float] = []

    for lbl in labels:
        tp = confusion[lbl][lbl]
        fp = sum(confusion[a][lbl] for a in labels if a != lbl)
        fn = sum(confusion[lbl][p] for p in labels if p != lbl)
        support = sum(confusion[lbl].values())

        prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0

        per_class[lbl] = {
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
            "support": support,
        }
        if support > 0:
            precisions.append(prec)
            recalls.append(rec)
            f1s.append(f1)

    return {
        "macro_precision": round(statistics.mean(precisions), 4) if precisions else 0.0,
        "macro_recall": round(statistics.mean(recalls), 4) if recalls else 0.0,
        "macro_f1": round(statistics.mean(f1s), 4) if f1s else 0.0,
        "per_class": per_class,
        "confusion_matrix": confusion,
    }


def _token_overlap_ratio(expected_text: str, actual_text: str) -> float:
    exp_tokens = {w for w in expected_text.lower().split() if len(w) > 2}
    act_tokens = {w for w in actual_text.lower().split() if len(w) > 2}
    if not exp_tokens:
        return 0.0
    return len(exp_tokens & act_tokens) / len(exp_tokens)


def run_evaluation(
    eval_path: Path = Path("data/evaluation_dataset.json"),
    historical_path: Path = Path("data/historical_tickets.json"),
    settings: Settings | None = None,
    retriever: SemanticRetriever | None = None,
    classifier: ClassifierProtocol | None = None,
    rag_pipeline: RagPipeline | None = None,
    run_llm_stages: bool = False,
) -> dict[str, Any]:
    """Execute reproducible evaluation across all 5 dimensions without fabricating metrics."""
    cfg = settings or get_settings()

    hist_raw = json.loads(historical_path.read_text(encoding="utf-8"))
    eval_raw = json.loads(eval_path.read_text(encoding="utf-8"))
    historical = [HistoricalTicketRecord.model_validate(item) for item in hist_raw["tickets"]]
    eval_cases = [
        EvaluationTicketRecord.model_validate(item) for item in eval_raw["evaluation_tickets"]
    ]
    validate_dataset_separation(historical, eval_cases)

    active_retriever = retriever
    if active_retriever is None:
        embeddings = get_langchain_embeddings(cfg.embedding_model)
        active_retriever = SemanticRetriever(settings=cfg, embeddings=embeddings)

    # Check if LLM evaluation can actually execute
    llm_executed = bool(run_llm_stages and (classifier is not None or cfg.has_groq_api_key()))
    active_classifier = classifier or (GroqTicketClassifier(cfg) if llm_executed else None)
    active_rag = rag_pipeline or (
        RagPipeline(settings=cfg, retriever=active_retriever) if llm_executed else None
    )

    # Dimension 2 accumulators (always executed against ChromaDB)
    p_at_k: dict[int, list[float]] = {1: [], 3: [], 5: []}
    r_at_k: dict[int, list[float]] = {1: [], 3: [], 5: []}
    mrr_scores: list[float] = []
    dup_tp = 0
    dup_fp = 0
    dup_fn = 0
    acl_leaks = 0
    retrieval_latencies_ms: list[float] = []

    # Dimension 1, 3, 4, 5 accumulators (when LLM stage executes)
    y_true_cat: list[str] = []
    y_pred_cat: list[str] = []
    subcat_hits = 0
    priority_hits = 0
    end_to_end_latencies_ms: list[float] = []

    usefulness_overlaps: list[float] = []
    insufficient_total = 0
    appropriate_escalations = 0
    unsupported_recs_on_insufficient = 0
    sufficient_total = 0
    incorrect_escalations = 0

    total_citations = 0
    valid_source_id_citations = 0
    accurate_excerpt_citations = 0
    relevant_evidence_citations = 0

    case_records: list[dict[str, Any]] = []
    observed_errors: list[str] = []

    for case in eval_cases:
        ticket = TicketInput(
            ticket_id=case.ticket_id,
            title=case.title,
            description=case.description,
            symptoms=case.symptoms,
            application=case.application,
            affected_service=case.affected_service,
            environment=case.environment,
            business_impact=case.business_impact,
        )

        t0 = time.perf_counter()
        retrieval = active_retriever.retrieve(
            ticket=ticket,
            access_scope=case.access_scope,
            filters=SearchFilters(top_k=5),
        )
        ret_ms = (time.perf_counter() - t0) * 1000.0
        retrieval_latencies_ms.append(ret_ms)

        returned_ids = [m.ticket_id for m in retrieval.matches]
        for forbidden in case.forbidden_ticket_ids:
            if forbidden in returned_ids:
                acl_leaks += 1
                observed_errors.append(f"{case.ticket_id}: leaked forbidden ticket {forbidden}")

        # Retrieval metrics on cases with ground-truth relevant IDs
        if case.relevant_historical_ticket_ids:
            expected_set = set(case.relevant_historical_ticket_ids)
            for k in (1, 3, 5):
                top_k_ids = returned_ids[:k]
                hits = sum(1 for tid in top_k_ids if tid in expected_set)
                p_at_k[k].append(hits / max(len(top_k_ids), 1) if top_k_ids else 0.0)
                r_at_k[k].append(hits / len(expected_set))

            rr = 0.0
            for rank_idx, tid in enumerate(returned_ids, start=1):
                if tid in expected_set:
                    rr = 1.0 / rank_idx
                    break
            mrr_scores.append(rr)
            if rr < 1.0:
                observed_errors.append(
                    f"{case.ticket_id}: expected relevant {case.relevant_historical_ticket_ids} at rank 1, got {returned_ids[:3]}"
                )

        # Duplicate candidate precision & recall (evaluating top-1 / flagged candidates)
        if not case.insufficient_evidence:
            predicted_dups = {m.ticket_id for m in retrieval.matches if m.is_duplicate_candidate}
            expected_dups = set(case.expected_duplicate_ids)
            dup_tp += len(predicted_dups & expected_dups)
            dup_fp += len(predicted_dups - expected_dups)
            dup_fn += len(expected_dups - predicted_dups)

        actual_entry: dict[str, Any] = {
            "ticket_id": case.ticket_id,
            "case_type": case.case_type,
            "title": case.title,
            "access_scope": case.access_scope,
            "expected": {
                "category": case.expected_category.value,
                "subcategory": case.expected_subcategory,
                "priority": case.expected_priority.value,
                "relevant_historical_ticket_ids": case.relevant_historical_ticket_ids,
                "expected_duplicate_ids": case.expected_duplicate_ids,
                "insufficient_evidence": case.insufficient_evidence,
            },
            "actual_retrieval": {
                "top_matches": [
                    {
                        "ticket_id": m.ticket_id,
                        "title": m.title,
                        "similarity_score": m.similarity_score,
                        "is_duplicate_candidate": m.is_duplicate_candidate,
                        "resolution": m.resolution,
                    }
                    for m in retrieval.matches[:3]
                ],
                "filtered_out_by_access_count": retrieval.filtered_out_by_access_count,
                "retrieval_latency_ms": round(ret_ms, 2),
            },
        }

        if llm_executed and active_classifier is not None and active_rag is not None:
            e2e_start = time.perf_counter()
            cls_res = active_classifier.classify(ticket)
            rag_res = active_rag.run(
                ticket=ticket,
                classification=cls_res,
                access_scope=case.access_scope,
                filters=SearchFilters(top_k=5),
                retrieval_result=retrieval,
            )
            e2e_ms = (time.perf_counter() - e2e_start) * 1000.0
            end_to_end_latencies_ms.append(e2e_ms)

            y_true_cat.append(case.expected_category.value)
            y_pred_cat.append(cls_res.category.value)
            if cls_res.subcategory.lower() == case.expected_subcategory.lower():
                subcat_hits += 1
            if cls_res.priority.value == case.expected_priority.value:
                priority_hits += 1

            # Fallback & Confidence evaluation
            if case.insufficient_evidence:
                insufficient_total += 1
                if rag_res.requires_human_review:
                    appropriate_escalations += 1
                else:
                    observed_errors.append(
                        f"{case.ticket_id}: insufficient-evidence ticket did not trigger human review"
                    )
                if len(rag_res.recommendations) > 0:
                    unsupported_recs_on_insufficient += 1
            else:
                sufficient_total += 1
                if rag_res.requires_human_review:
                    incorrect_escalations += 1

            # Resolution usefulness vs expected resolution evidence
            if case.expected_resolution_evidence and rag_res.recommendations:
                combined_rec = " ".join(
                    " ".join([r.summary, *r.steps]) for r in rag_res.recommendations
                )
                best_overlap = max(
                    _token_overlap_ratio(exp_ev, combined_rec)
                    for exp_ev in case.expected_resolution_evidence
                )
                usefulness_overlaps.append(best_overlap)
            elif case.expected_resolution_evidence:
                usefulness_overlaps.append(0.0)

            # Traceability evaluation
            ret_docs_by_id = {
                m.ticket_id: RetrievedDocument(
                    source_id=m.ticket_id,
                    source_type=m.metadata.get("source_type", "historical_ticket"),
                    title=m.title,
                    document_text=" ".join(m.symptoms),
                    resolution_text=m.resolution,
                    similarity_score=m.similarity_score,
                )
                for m in retrieval.matches
            }
            for rec in rag_res.recommendations:
                for ev in rec.evidence:
                    total_citations += 1
                    src_doc = ret_docs_by_id.get(ev.source_ticket_id)
                    if src_doc is not None:
                        valid_source_id_citations += 1
                        if verify_excerpt_in_document(ev.excerpt, src_doc):
                            accurate_excerpt_citations += 1
                        if src_doc.similarity_score >= cfg.retrieval_similarity_threshold:
                            relevant_evidence_citations += 1

            actual_entry["actual_ai"] = {
                "classification": cls_res.model_dump(mode="json"),
                "recommendations": [r.model_dump(mode="json") for r in rag_res.recommendations],
                "recommendation_confidence": rag_res.recommendation_confidence,
                "requires_human_review": rag_res.requires_human_review,
                "escalation_reason": rag_res.escalation_reason,
                "end_to_end_latency_ms": round(e2e_ms, 2),
            }
        else:
            actual_entry["actual_ai"] = {
                "status": "not_executed_missing_groq_api_key",
            }

        case_records.append(actual_entry)

    # Aggregate Dimension 1
    if llm_executed and y_true_cat:
        cat_acc = sum(1 for a, p in zip(y_true_cat, y_pred_cat) if a == p) / len(y_true_cat)
        prf1 = _compute_prf1(y_true_cat, y_pred_cat)
        dim1 = {
            "executed": True,
            "sample_size": len(y_true_cat),
            "category_accuracy": round(cat_acc, 4),
            "subcategory_accuracy": round(subcat_hits / len(y_true_cat), 4),
            "priority_accuracy": round(priority_hits / len(y_true_cat), 4),
            **prf1,
        }
    else:
        dim1 = {
            "executed": False,
            "reason": "GROQ_API_KEY not configured or --live-groq not enabled; classification metrics not fabricated.",
            "sample_size": len(eval_cases),
        }

    # Aggregate Dimension 2
    dup_prec = dup_tp / (dup_tp + dup_fp) if (dup_tp + dup_fp) > 0 else 0.0
    dup_rec = dup_tp / (dup_tp + dup_fn) if (dup_tp + dup_fn) > 0 else 0.0
    dim2 = {
        "executed": True,
        "retrieval_sample_size": len(mrr_scores),
        "duplicate_eval_sample_size": sum(1 for c in eval_cases if not c.insufficient_evidence),
        "precision_at_1": round(statistics.mean(p_at_k[1]), 4) if p_at_k[1] else 0.0,
        "precision_at_3": round(statistics.mean(p_at_k[3]), 4) if p_at_k[3] else 0.0,
        "precision_at_5": round(statistics.mean(p_at_k[5]), 4) if p_at_k[5] else 0.0,
        "recall_at_1": round(statistics.mean(r_at_k[1]), 4) if r_at_k[1] else 0.0,
        "recall_at_3": round(statistics.mean(r_at_k[3]), 4) if r_at_k[3] else 0.0,
        "recall_at_5": round(statistics.mean(r_at_k[5]), 4) if r_at_k[5] else 0.0,
        "mrr": round(statistics.mean(mrr_scores), 4) if mrr_scores else 0.0,
        "duplicate_candidate_precision": round(dup_prec, 4),
        "duplicate_candidate_recall": round(dup_rec, 4),
        "duplicate_tp": dup_tp,
        "duplicate_fp": dup_fp,
        "duplicate_fn": dup_fn,
        "acl_leak_count": acl_leaks,
    }

    # Aggregate Dimension 3, 4, 5
    if llm_executed:
        dim3 = {
            "executed": True,
            "sample_size": len(usefulness_overlaps),
            "mean_expected_evidence_overlap": round(statistics.mean(usefulness_overlaps), 4)
            if usefulness_overlaps
            else 0.0,
            "analyst_review_rubric": [
                "relevance (1-5)",
                "actionability (1-5)",
                "usefulness (useful | incorrect | unresolved)",
            ],
        }
        dim4 = {
            "executed": True,
            "insufficient_sample_size": insufficient_total,
            "sufficient_sample_size": sufficient_total,
            "appropriate_escalation_rate": round(
                appropriate_escalations / max(insufficient_total, 1), 4
            ),
            "unsupported_recommendation_rate": round(
                unsupported_recs_on_insufficient / max(insufficient_total, 1), 4
            ),
            "incorrect_escalation_rate": round(
                incorrect_escalations / max(sufficient_total, 1), 4
            ),
        }
        dim5 = {
            "executed": True,
            "total_citations_checked": total_citations,
            "source_ticket_id_validity_rate": round(
                valid_source_id_citations / total_citations, 4
            )
            if total_citations
            else 1.0,
            "evidence_excerpt_accuracy_rate": round(
                accurate_excerpt_citations / total_citations, 4
            )
            if total_citations
            else 1.0,
            "supporting_evidence_relevance_rate": round(
                relevant_evidence_citations / total_citations, 4
            )
            if total_citations
            else 1.0,
        }
    else:
        reason = "GROQ_API_KEY not configured or --live-groq not enabled."
        dim3 = {"executed": False, "reason": reason}
        dim4 = {"executed": False, "reason": reason}
        dim5 = {"executed": False, "reason": reason}

    sorted_ret = sorted(retrieval_latencies_ms)
    ret_p95_idx = min(len(sorted_ret) - 1, int(0.95 * len(sorted_ret))) if sorted_ret else 0
    latency_summary: dict[str, Any] = {
        "retrieval_mean_ms": round(statistics.mean(sorted_ret), 2) if sorted_ret else 0.0,
        "retrieval_p95_ms": round(sorted_ret[ret_p95_idx], 2) if sorted_ret else 0.0,
        "mttr_note": (
            "AI pipeline latency measures compute processing time only. "
            "MTTR is computed by the Express application backend using ticket creation and resolution timestamps (FR-09)."
        ),
    }
    if end_to_end_latencies_ms:
        sorted_e2e = sorted(end_to_end_latencies_ms)
        e2e_p95_idx = min(len(sorted_e2e) - 1, int(0.95 * len(sorted_e2e)))
        latency_summary["end_to_end_mean_ms"] = round(statistics.mean(sorted_e2e), 2)
        latency_summary["end_to_end_p95_ms"] = round(sorted_e2e[e2e_p95_idx], 2)

    return {
        "generated_at": _utc_now_iso(),
        "historical_dataset": str(historical_path),
        "historical_index_count": len(historical),
        "evaluation_dataset": str(eval_path),
        "evaluation_sample_size": len(eval_cases),
        "groq_model": cfg.groq_model,
        "embedding_model": cfg.embedding_model,
        "llm_stages_executed": llm_executed,
        "dimensions": {
            "1_classification_quality": dim1,
            "2_duplicate_retrieval_quality": dim2,
            "3_resolution_usefulness": dim3,
            "4_confidence_and_fallback": dim4,
            "5_traceability": dim5,
        },
        "latency": latency_summary,
        "observed_errors": observed_errors,
        "limitations": [
            "Datasets are synthetic and de-identified; real enterprise ticket noise and phrasing diversity may differ.",
            "When GROQ_API_KEY is not set, LLM-dependent dimensions (classification, RAG usefulness, live traceability) are reported as unexecuted rather than fabricated.",
            "AI latency is not MTTR; MTTR requires Express backend ticket creation and resolution timestamps.",
        ],
        "cases": case_records,
    }


def render_markdown_report(results: dict[str, Any]) -> str:
    """Render evaluation results dict into a clear, factual Markdown report."""
    dims = results["dimensions"]
    d1 = dims["1_classification_quality"]
    d2 = dims["2_duplicate_retrieval_quality"]
    d3 = dims["3_resolution_usefulness"]
    d4 = dims["4_confidence_and_fallback"]
    d5 = dims["5_traceability"]
    lat = results["latency"]

    lines = [
        "# ResolveIQ AI Evaluation Report",
        "",
        f"- **Generated At:** `{results['generated_at']}`",
        f"- **Historical Retrieval Index:** `{results['historical_dataset']}` ({results['historical_index_count']} tickets)",
        f"- **Separate Evaluation Dataset:** `{results['evaluation_dataset']}` ({results['evaluation_sample_size']} incoming tickets; verified zero overlap)",
        f"- **Embedding Model:** `{results['embedding_model']}`",
        f"- **Configured Groq Model:** `{results['groq_model']}`",
        f"- **Live Groq Stages Executed:** `{results['llm_stages_executed']}`",
        "",
        "---",
        "",
        "## 1. Classification Quality",
    ]
    if d1.get("executed"):
        lines.extend(
            [
                f"- **Sample Size:** {d1['sample_size']}",
                f"- **Category Accuracy:** `{d1['category_accuracy']}`",
                f"- **Subcategory Accuracy:** `{d1['subcategory_accuracy']}`",
                f"- **Priority Accuracy:** `{d1['priority_accuracy']}`",
                f"- **Macro Precision / Recall / F1:** `{d1['macro_precision']}` / `{d1['macro_recall']}` / `{d1['macro_f1']}`",
                "",
                "### Confusion Matrix (Actual rows × Predicted columns)",
                "```json",
                json.dumps(d1["confusion_matrix"], indent=2),
                "```",
            ]
        )
    else:
        lines.append(f"- **Status:** Not executed (`{d1.get('reason')}`)")

    lines.extend(
        [
            "",
            "## 2. Duplicate & Retrieval Quality (Executed on ChromaDB + `all-MiniLM-L6-v2`)",
            f"- **Retrieval Sample Size (queries with relevant historical targets):** {d2['retrieval_sample_size']}",
            f"- **Duplicate Eval Sample Size:** {d2['duplicate_eval_sample_size']}",
            f"- **Precision@1 / @3 / @5:** `{d2['precision_at_1']}` / `{d2['precision_at_3']}` / `{d2['precision_at_5']}`",
            f"- **Recall@1 / @3 / @5:** `{d2['recall_at_1']}` / `{d2['recall_at_3']}` / `{d2['recall_at_5']}`",
            f"- **Mean Reciprocal Rank (MRR):** `{d2['mrr']}`",
            f"- **Duplicate Candidate Precision / Recall:** `{d2['duplicate_candidate_precision']}` / `{d2['duplicate_candidate_recall']}` (TP={d2['duplicate_tp']}, FP={d2['duplicate_fp']}, FN={d2['duplicate_fn']})",
            f"- **Unauthorized Access Leaks:** `{d2['acl_leak_count']}`",
            "",
            "## 3. Resolution Usefulness",
        ]
    )
    if d3.get("executed"):
        lines.extend(
            [
                f"- **Mean Expected Evidence Token Overlap:** `{d3['mean_expected_evidence_overlap']}` (sample={d3['sample_size']})",
                "- **Human Analyst Review Rubric:** Relevance (1–5), Actionability (1–5), Verdict (`useful` / `incorrect` / `unresolved`).",
            ]
        )
    else:
        lines.append(f"- **Status:** Not executed (`{d3.get('reason')}`)")

    lines.extend(["", "## 4. Confidence & Fallback"])
    if d4.get("executed"):
        lines.extend(
            [
                f"- **Appropriate Escalation Rate (insufficient cases, n={d4['insufficient_sample_size']}):** `{d4['appropriate_escalation_rate']}`",
                f"- **Unsupported Recommendation Rate:** `{d4['unsupported_recommendation_rate']}`",
                f"- **Incorrect Escalation Rate (sufficient cases, n={d4['sufficient_sample_size']}):** `{d4['incorrect_escalation_rate']}`",
            ]
        )
    else:
        lines.append(f"- **Status:** Not executed (`{d4.get('reason')}`)")

    lines.extend(["", "## 5. Traceability"])
    if d5.get("executed"):
        lines.extend(
            [
                f"- **Total Citations Checked:** {d5['total_citations_checked']}",
                f"- **Source Ticket ID Validity Rate:** `{d5['source_ticket_id_validity_rate']}`",
                f"- **Evidence Excerpt Accuracy Rate:** `{d5['evidence_excerpt_accuracy_rate']}`",
                f"- **Supporting Evidence Relevance Rate:** `{d5['supporting_evidence_relevance_rate']}`",
            ]
        )
    else:
        lines.append(f"- **Status:** Not executed (`{d5.get('reason')}`)")

    lines.extend(
        [
            "",
            "## 6. AI Pipeline Latency (Distinct from Backend MTTR)",
            f"- **Retrieval Mean / P95 Latency:** `{lat['retrieval_mean_ms']} ms` / `{lat['retrieval_p95_ms']} ms`",
        ]
    )
    if "end_to_end_mean_ms" in lat:
        lines.append(
            f"- **End-to-End AI Mean / P95 Latency:** `{lat['end_to_end_mean_ms']} ms` / `{lat['end_to_end_p95_ms']} ms`"
        )
    lines.append(f"- **Note:** {lat['mttr_note']}")

    lines.extend(["", "## 7. Observed Errors & Missed Cases"])
    if results["observed_errors"]:
        for err in results["observed_errors"][:15]:
            lines.append(f"- {err}")
    else:
        lines.append("- None observed.")

    lines.extend(["", "## 8. Known Limitations"])
    for lim in results["limitations"]:
        lines.append(f"- {lim}")

    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ResolveIQ 5-dimension evaluation harness.")
    parser.add_argument("--eval-dataset", type=Path, default=Path("data/evaluation_dataset.json"))
    parser.add_argument("--historical-dataset", type=Path, default=Path("data/historical_tickets.json"))
    parser.add_argument("--output-json", type=Path, default=Path("evaluation/results.json"))
    parser.add_argument("--output-md", type=Path, default=Path("evaluation/evaluation_report.md"))
    parser.add_argument("--live-groq", action="store_true", help="Run live Groq classification & RAG.")
    args = parser.parse_args()

    results = run_evaluation(
        eval_path=args.eval_dataset,
        historical_path=args.historical_dataset,
        run_llm_stages=args.live_groq,
    )
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    args.output_md.write_text(render_markdown_report(results), encoding="utf-8")
    print(f"Wrote {args.output_json} and {args.output_md}")


if __name__ == "__main__":
    main()
