"""FR-04 independent evidence grounding, authorization, and contradiction validator."""

from __future__ import annotations

import re
from typing import Sequence

from pydantic import BaseModel, Field

from app.config import Settings
from app.schemas import (
    AccessContext,
    EvidenceItem,
    GeneratedRecommendationDraft,
    ResolutionRecommendation,
    RetrievedDocument,
)
from app.security import contains_injection_pattern, is_document_accessible

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "then",
        "after",
        "user",
        "check",
        "verify",
        "issue",
    }
)

# Mutually opposing remediation terms across high-similarity retrieved cases
_OPPOSING_ACTION_PAIRS: tuple[tuple[str, str], ...] = (
    ("wait", "reinstall"),
    ("enable", "disable"),
    ("increase", "decrease"),
    ("keep", "revoke"),
    ("flush", "reimage"),
    ("reboot", "reimage"),
)

_UNSAFE_AUTO_ACTION_RE = re.compile(
    r"(auto-?close\s+ticket|close\s+ticket\s+automatically|rm\s+-rf|"
    r"curl\s+.+\|\s*(?:sh|bash)|bypass\s+approval)",
    re.IGNORECASE,
)


def _normalize_ws(text: str) -> str:
    return " ".join(text.lower().split())


def _content_tokens(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS and len(t) > 1}


def verify_excerpt_in_document(excerpt: str, doc: RetrievedDocument) -> bool:
    """Verify quoted excerpt exists in the historical document (exact or >=85% token overlap)."""
    norm_excerpt = _normalize_ws(excerpt)
    if not norm_excerpt or len(norm_excerpt) < 4:
        return False

    corpus = _normalize_ws(f"{doc.title} {doc.document_text} {doc.resolution_text}")
    if norm_excerpt in corpus:
        return True

    excerpt_tokens = _content_tokens(norm_excerpt)
    if len(excerpt_tokens) < 3:
        return False
    corpus_tokens = _content_tokens(corpus)
    overlap = len(excerpt_tokens & corpus_tokens) / len(excerpt_tokens)
    return overlap >= 0.85


def _steps_supported_by_docs(
    rec: ResolutionRecommendation,
    cited_docs: Sequence[RetrievedDocument],
) -> bool:
    """Ensure recommendation steps share grounded terminology with cited historical resolutions."""
    combined_rec_text = " ".join([rec.title, rec.summary, *rec.steps]).strip()
    if not combined_rec_text:
        return False

    if contains_injection_pattern(combined_rec_text) or _UNSAFE_AUTO_ACTION_RE.search(
        combined_rec_text
    ):
        return False

    rec_tokens = _content_tokens(" ".join(rec.steps) or combined_rec_text)
    if not rec_tokens:
        return False

    evidence_tokens: set[str] = set()
    for doc in cited_docs:
        evidence_tokens |= _content_tokens(f"{doc.title} {doc.document_text} {doc.resolution_text}")

    shared = rec_tokens & evidence_tokens
    return len(shared) >= 2 or (len(shared) / len(rec_tokens)) >= 0.25


def detect_contradictory_evidence(
    relevant_docs: Sequence[RetrievedDocument],
    llm_conflict_flag: bool = False,
    llm_conflict_summary: str | None = None,
) -> tuple[bool, str | None]:
    """Detect explicit or programmatic contradictions across relevant historical resolutions."""
    if llm_conflict_flag:
        return True, llm_conflict_summary or "Retrieved sources suggest conflicting fixes."

    if len(relevant_docs) < 2:
        return False, None

    top_a, top_b = relevant_docs[0], relevant_docs[1]
    # Only compare top candidates that are closely ranked and address the same symptom/context
    if abs(top_a.similarity_score - top_b.similarity_score) > 0.10:
        return False, None
    if min(top_a.similarity_score, top_b.similarity_score) < 0.70:
        return False, None

    context_a = _content_tokens(f"{top_a.title} {top_a.document_text}")
    context_b = _content_tokens(f"{top_b.title} {top_b.document_text}")
    if len(context_a & context_b) < 2:
        return False, None

    res_a = top_a.resolution_text.lower()
    res_b = top_b.resolution_text.lower()
    if not res_a or not res_b:
        return False, None

    for term_x, term_y in _OPPOSING_ACTION_PAIRS:
        if (term_x in res_a and term_y in res_b) or (term_y in res_a and term_x in res_b):
            return (
                True,
                f"Historical cases {top_a.source_id} and {top_b.source_id} suggest opposing actions ({term_x} vs {term_y}).",
            )

    tokens_a = _content_tokens(res_a)
    tokens_b = _content_tokens(res_b)
    if tokens_a and tokens_b:
        jaccard = len(tokens_a & tokens_b) / len(tokens_a | tokens_b)
        if jaccard < 0.08:
            return (
                True,
                f"Historical cases {top_a.source_id} and {top_b.source_id} propose disjoint, conflicting resolutions for similar symptoms.",
            )

    return False, None


class EvidenceValidationResult(BaseModel):
    """Structured audit output from FR-04 evidence validation."""

    valid_recommendations: list[ResolutionRecommendation] = Field(default_factory=list)
    authorized_docs: list[RetrievedDocument] = Field(default_factory=list)
    relevant_docs: list[RetrievedDocument] = Field(default_factory=list)
    rejected_fabricated_ids: list[str] = Field(default_factory=list)
    rejected_unauthorized_ids: list[str] = Field(default_factory=list)
    rejected_inaccurate_excerpts: list[str] = Field(default_factory=list)
    rejected_irrelevant_ids: list[str] = Field(default_factory=list)
    rejected_unsupported_recommendations: int = 0
    contradiction_detected: bool = False
    contradiction_reason: str | None = None
    insufficient_evidence: bool = False
    insufficient_reason: str | None = None


def validate_evidence(
    retrieved_docs: Sequence[RetrievedDocument],
    draft: GeneratedRecommendationDraft,
    settings: Settings,
    access_context: AccessContext | None = None,
) -> EvidenceValidationResult:
    """Validate citations, excerpts, access scope, relevance, and contradictions (FR-04)."""
    authorized_docs: list[RetrievedDocument] = []
    unauthorized_ids: list[str] = []

    for doc in retrieved_docs:
        if access_context is not None and not is_document_accessible(
            {"access_tier": doc.access_tier, "department": doc.department},
            access_context,
        ):
            unauthorized_ids.append(doc.source_id)
            continue
        authorized_docs.append(doc)

    relevant_docs = [
        doc
        for doc in authorized_docs
        if doc.similarity_score >= settings.retrieval_similarity_threshold
    ]
    docs_by_id = {doc.source_id: doc for doc in authorized_docs}
    relevant_ids = {doc.source_id for doc in relevant_docs}
    unauthorized_set = set(unauthorized_ids)

    insufficient = len(relevant_docs) == 0
    insufficient_reason: str | None = None
    if not authorized_docs:
        insufficient_reason = "No authorized historical tickets or knowledge articles matched."
    elif not relevant_docs:
        top_sim = max((d.similarity_score for d in authorized_docs), default=0.0)
        insufficient_reason = (
            f"Top retrieval similarity ({top_sim:.2f}) is below threshold "
            f"({settings.retrieval_similarity_threshold:.2f})."
        )

    contradiction_detected, contradiction_reason = detect_contradictory_evidence(
        relevant_docs=relevant_docs,
        llm_conflict_flag=draft.evidence_conflict_detected,
        llm_conflict_summary=draft.conflict_summary,
    )

    rejected_fabricated: list[str] = []
    rejected_unauthorized: list[str] = list(unauthorized_ids)
    rejected_inaccurate: list[str] = []
    rejected_irrelevant: list[str] = []
    rejected_unsupported = 0
    valid_recommendations: list[ResolutionRecommendation] = []

    for rec in draft.recommendations:
        verified_evidence: list[EvidenceItem] = []
        cited_docs: list[RetrievedDocument] = []

        for item in rec.evidence:
            src_id = item.source_ticket_id.strip()
            if src_id in unauthorized_set:
                rejected_unauthorized.append(src_id)
                continue

            source_doc = docs_by_id.get(src_id)
            if source_doc is None:
                rejected_fabricated.append(src_id)
                continue

            if src_id not in relevant_ids:
                rejected_irrelevant.append(src_id)
                continue

            if not verify_excerpt_in_document(item.excerpt, source_doc):
                rejected_inaccurate.append(src_id)
                continue

            verified_evidence.append(
                EvidenceItem(
                    source_ticket_id=source_doc.source_id,
                    excerpt=item.excerpt.strip(),
                    reason=item.reason.strip(),
                    source_type=source_doc.source_type,
                )
            )
            cited_docs.append(source_doc)

        if not verified_evidence or not _steps_supported_by_docs(rec, cited_docs):
            rejected_unsupported += 1
            continue

        rank = len(valid_recommendations) + 1
        valid_recommendations.append(
            ResolutionRecommendation(
                recommendation_id=f"REC-{rank:03d}",
                rank=rank,
                title=rec.title.strip(),
                summary=rec.summary.strip(),
                steps=[step.strip() for step in rec.steps if step.strip()],
                confidence=round(float(rec.confidence), 4),
                evidence=verified_evidence,
                requires_analyst_oversight=True,
            )
        )

    # Suppress recommendations whenever evidence is contradictory or insufficient
    if contradiction_detected or insufficient:
        valid_recommendations = []

    return EvidenceValidationResult(
        valid_recommendations=valid_recommendations,
        authorized_docs=authorized_docs,
        relevant_docs=relevant_docs,
        rejected_fabricated_ids=list(dict.fromkeys(rejected_fabricated)),
        rejected_unauthorized_ids=list(dict.fromkeys(rejected_unauthorized)),
        rejected_inaccurate_excerpts=list(dict.fromkeys(rejected_inaccurate)),
        rejected_irrelevant_ids=list(dict.fromkeys(rejected_irrelevant)),
        rejected_unsupported_recommendations=rejected_unsupported,
        contradiction_detected=contradiction_detected,
        contradiction_reason=contradiction_reason,
        insufficient_evidence=insufficient,
        insufficient_reason=insufficient_reason,
    )
