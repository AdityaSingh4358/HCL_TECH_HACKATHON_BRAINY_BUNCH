"""FR-02 semantic retrieval and duplicate detection over ChromaDB."""

from __future__ import annotations

import re
from typing import Any, Literal, Sequence

import chromadb
from chromadb.api import ClientAPI
from langchain_core.embeddings import Embeddings
from pydantic import BaseModel, Field

from app.config import Settings
from app.ingest import get_langchain_embeddings
from app.schemas import AccessContext, SearchFilters, SimilarTicketMatch, TicketInput
from app.security import (
    build_chroma_where_filter,
    is_document_accessible,
    matches_date_range,
)
from app.vector_store import _build_fr07_only_where

_ERROR_CODE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:error|err|event\s+id)\s*[:#-]?\s*(\d{3,5}(?:\.\d+)?)\b", re.IGNORECASE),
    re.compile(r"\b(?:http|status)\s*(\d{3})\b", re.IGNORECASE),
    re.compile(r"\b(5\d{2}\s+\d\.\d\.\d{1,3})\b"),
    re.compile(r"\b(0x[0-9a-f]{4,8})\b", re.IGNORECASE),
    re.compile(r"\b(DNS_PROBE_[A-Z0-9_]+|NET::ERR_[A-Z0-9_]+|AADSTS\d+|CLR20r\d+|SQLSTATE\s+[0-9A-Z]{5})\b", re.IGNORECASE),
)


def build_searchable_query_text(ticket: TicketInput) -> str:
    """Combine ticket title, description, symptoms, and affected_service into query text.

    Matches the exact document template used during offline ingestion (`app/ingest.py`).
    """
    symptoms_text = "; ".join(ticket.symptoms) if ticket.symptoms else "None"
    affected = ticket.affected_service or "Unspecified"
    return (
        f"Title: {ticket.title}\n"
        f"Description: {ticket.description}\n"
        f"Symptoms: {symptoms_text}\n"
        f"Affected Service: {affected}"
    )


def cosine_distance_to_similarity(cosine_distance: float) -> float:
    """Convert ChromaDB cosine distance (1 - cos_sim) into similarity in [0.0, 1.0].

    Note: Cosine similarity measures vector orientation alignment, NOT a calibrated
    probability or downstream decision confidence.
    """
    return round(max(0.0, min(1.0, 1.0 - float(cosine_distance))), 4)


def extract_error_codes(text: str) -> set[str]:
    """Extract normalized technical error codes from ticket/document text."""
    codes: set[str] = set()
    for pattern in _ERROR_CODE_PATTERNS:
        for match in pattern.findall(text):
            normalized = " ".join(str(match).upper().split())
            if normalized:
                codes.add(normalized)
    return codes


def _parse_symptoms(meta: dict[str, Any], document_text: str) -> list[str]:
    """Extract historical symptoms from metadata or ingested document text fallback."""
    raw_meta = str(meta.get("symptoms") or "").strip()
    if raw_meta:
        return [s.strip() for s in raw_meta.split(";") if s.strip()]

    for line in document_text.splitlines():
        if line.lower().startswith("symptoms:"):
            val = line.split(":", 1)[1].strip()
            if val and val.lower() != "none":
                return [s.strip() for s in val.split(";") if s.strip()]
    return []


class RetrievedTicketCandidate(BaseModel):
    """FR-02 retrieved historical ticket with similarity, metadata, and duplicate flag."""

    ticket_id: str
    title: str
    symptoms: list[str] = Field(default_factory=list)
    resolution: str = ""
    similarity_score: float = Field(..., ge=0.0, le=1.0)
    cosine_similarity: float = Field(..., ge=0.0, le=1.0)
    cosine_distance: float = Field(..., ge=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    is_duplicate_candidate: bool = False
    relation_classification: Literal[
        "potential_duplicate",
        "related_incident",
        "weak_match",
    ] = "weak_match"
    match_reason: str = ""

    def to_similar_ticket_match(self) -> SimilarTicketMatch:
        """Convert candidate into the Express-contract SimilarTicketMatch DTO."""
        excerpt = self.resolution.strip().replace("\n", " ")
        if len(excerpt) > 280:
            excerpt = excerpt[:277].rstrip() + "..."
        return SimilarTicketMatch(
            ticket_id=self.ticket_id,
            title=self.title,
            similarity=self.similarity_score,
            is_duplicate_candidate=self.is_duplicate_candidate,
            source_type=self.metadata.get("source_type", "historical_ticket"),
            affected_service=self.metadata.get("affected_service") or None,
            application=self.metadata.get("application") or None,
            status=self.metadata.get("status") or None,
            environment=self.metadata.get("environment") or None,
            assignment_group=self.metadata.get("assignment_group") or None,
            resolved_at=self.metadata.get("resolved_at") or None,
            excerpt=excerpt,
            match_reason=self.match_reason,
        )


class RetrievalSearchResult(BaseModel):
    """Result container returned by SemanticRetriever including weak/empty indicators."""

    query_ticket_id: str
    matches: list[RetrievedTicketCandidate] = Field(default_factory=list)
    filtered_out_by_access_count: int = 0
    is_empty: bool = True
    has_relevant_matches: bool = False
    weak_match_only: bool = False
    top_similarity: float = 0.0


class SemanticRetriever:
    """Retrieves and ranks similar historical tickets from ChromaDB with ACL enforcement."""

    def __init__(
        self,
        settings: Settings,
        embeddings: Embeddings | None = None,
        client: ClientAPI | None = None,
        collection_name: str | None = None,
    ) -> None:
        self._settings = settings
        self._embeddings: Embeddings = embeddings or get_langchain_embeddings(
            settings.embedding_model
        )
        self._client = client or chromadb.PersistentClient(path=settings.chroma_persist_dir)
        self._collection = self._client.get_or_create_collection(
            name=collection_name or settings.chroma_collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def retrieve(
        self,
        ticket: TicketInput,
        access_scope: Sequence[str] | None = None,
        access_context: AccessContext | None = None,
        filters: SearchFilters | None = None,
        predicted_category: str | None = None,  # Explicitly ignored for hard filtering
    ) -> RetrievalSearchResult:
        """Retrieve top-K authorized historical tickets and flag duplicate candidates.

        Note: `predicted_category` is deliberately NOT applied as a ChromaDB hard filter
        so an inaccurate classification cannot hide relevant historical evidence.
        """
        _ = predicted_category  # Retained in signature to document non-exclusion invariant
        effective_acl = access_context or AccessContext(
            allowed_access_tiers=list(access_scope) if access_scope else ["public"]
        )
        active_filters = filters or SearchFilters()

        total_docs = int(self._collection.count())
        if total_docs == 0:
            return RetrievalSearchResult(
                query_ticket_id=ticket.ticket_id,
                matches=[],
                filtered_out_by_access_count=0,
                is_empty=True,
                has_relevant_matches=False,
                weak_match_only=False,
                top_similarity=0.0,
            )

        query_text = build_searchable_query_text(ticket)
        query_embedding = self._embeddings.embed_query(query_text)
        query_error_codes = extract_error_codes(
            f"{ticket.title} {ticket.description} {' '.join(ticket.symptoms)}"
        )

        # Fetch a wider pool before metadata/date/reranking so top-K stays accurate
        fetch_k = min(total_docs, max(active_filters.top_k * 3, 15))
        where_filter = build_chroma_where_filter(effective_acl, active_filters)

        raw = self._collection.query(
            query_embeddings=[query_embedding],
            n_results=fetch_k,
            where=where_filter,
            include=["documents", "metadatas", "distances"],
        )

        ids_list = (raw.get("ids") or [[]])[0]
        docs_list = (raw.get("documents") or [[]])[0]
        metas_list = (raw.get("metadatas") or [[]])[0]
        dists_list = (raw.get("distances") or [[]])[0]

        candidates: list[RetrievedTicketCandidate] = []
        authorized_ids: set[str] = set()

        dup_thresh = self._settings.duplicate_similarity_threshold
        rel_thresh = self._settings.retrieval_similarity_threshold

        for doc_id, doc_text, meta, dist in zip(ids_list, docs_list, metas_list, dists_list):
            meta_dict = dict(meta or {})
            if not is_document_accessible(meta_dict, effective_acl):
                continue

            created_at = str(meta_dict.get("created_at") or "").strip() or None
            if not matches_date_range(created_at, active_filters.date_from, active_filters.date_to):
                continue

            authorized_ids.add(doc_id)
            cos_sim = cosine_distance_to_similarity(float(dist))
            symptoms = _parse_symptoms(meta_dict, str(doc_text or ""))
            resolution = str(
                meta_dict.get("resolution") or meta_dict.get("resolution_text") or ""
            ).strip()
            title = str(meta_dict.get("title") or doc_id)
            ticket_id = str(meta_dict.get("ticket_id") or meta_dict.get("source_id") or doc_id)

            score, reasons, code_conflict = self._score_candidate(
                ticket=ticket,
                query_error_codes=query_error_codes,
                cos_sim=cos_sim,
                meta=meta_dict,
                doc_text=str(doc_text or ""),
                title=title,
                symptoms=symptoms,
            )

            source_type = str(meta_dict.get("source_type") or "historical_ticket")
            is_dup = (
                source_type == "historical_ticket"
                and not code_conflict
                and score >= dup_thresh
            )

            if is_dup:
                relation: Literal["potential_duplicate", "related_incident", "weak_match"] = (
                    "potential_duplicate"
                )
                reasons.append("exceeds duplicate similarity threshold")
            elif score >= rel_thresh:
                relation = "related_incident"
            else:
                relation = "weak_match"

            candidates.append(
                RetrievedTicketCandidate(
                    ticket_id=ticket_id,
                    title=title,
                    symptoms=symptoms,
                    resolution=resolution,
                    similarity_score=score,
                    cosine_similarity=cos_sim,
                    cosine_distance=round(float(dist), 4),
                    metadata=meta_dict,
                    is_duplicate_candidate=is_dup,
                    relation_classification=relation,
                    match_reason="; ".join(reasons) + ".",
                )
            )

        candidates.sort(
            key=lambda item: (item.is_duplicate_candidate, item.similarity_score),
            reverse=True,
        )
        top_candidates = candidates[: active_filters.top_k]

        # Count withheld restricted docs via ID-only query (never loads unauthorized payloads)
        fr07_where = _build_fr07_only_where(active_filters)
        unfiltered = self._collection.query(
            query_embeddings=[query_embedding],
            n_results=min(active_filters.top_k, total_docs),
            where=fr07_where,
            include=[],
        )
        unfiltered_ids = set((unfiltered.get("ids") or [[]])[0])
        withheld_count = len(unfiltered_ids - authorized_ids)

        top_sim = top_candidates[0].similarity_score if top_candidates else 0.0
        has_relevant = any(c.similarity_score >= rel_thresh for c in top_candidates)

        return RetrievalSearchResult(
            query_ticket_id=ticket.ticket_id,
            matches=top_candidates,
            filtered_out_by_access_count=withheld_count,
            is_empty=len(top_candidates) == 0,
            has_relevant_matches=has_relevant,
            weak_match_only=bool(top_candidates) and not has_relevant,
            top_similarity=top_sim,
        )

    @staticmethod
    def _score_candidate(
        ticket: TicketInput,
        query_error_codes: set[str],
        cos_sim: float,
        meta: dict[str, Any],
        doc_text: str,
        title: str,
        symptoms: list[str],
    ) -> tuple[float, list[str], bool]:
        """Adjust cosine similarity using metadata consistency and error-code alignment."""
        adjustment = 0.0
        reasons = [f"Cosine similarity {cos_sim:.2f}"]
        code_conflict = False

        doc_app = str(meta.get("application") or "").strip()
        if ticket.application and doc_app and ticket.application.strip().lower() == doc_app.lower():
            adjustment += 0.04
            reasons.append(f"matching application ({doc_app})")

        doc_svc = str(meta.get("affected_service") or "").strip()
        if (
            ticket.affected_service
            and doc_svc
            and ticket.affected_service.strip().lower() == doc_svc.lower()
        ):
            adjustment += 0.04
            reasons.append(f"matching service ({doc_svc})")

        doc_env = str(meta.get("environment") or "").strip()
        if ticket.environment and doc_env:
            if ticket.environment.strip().lower() == doc_env.lower():
                adjustment += 0.03
                reasons.append(f"matching environment ({doc_env})")
            else:
                adjustment -= 0.04
                reasons.append(f"different environment ({doc_env})")

        doc_codes = extract_error_codes(f"{title} {doc_text} {' '.join(symptoms)}")
        if query_error_codes and doc_codes:
            shared = sorted(query_error_codes & doc_codes)
            if shared:
                adjustment += 0.06
                reasons.append(f"matching error code(s): {', '.join(shared)}")
            else:
                adjustment -= 0.06
                code_conflict = True
                reasons.append(
                    f"divergent error code(s) ({', '.join(sorted(doc_codes))})"
                )

        final_score = round(max(0.0, min(1.0, cos_sim + adjustment)), 4)
        return final_score, reasons, code_conflict
