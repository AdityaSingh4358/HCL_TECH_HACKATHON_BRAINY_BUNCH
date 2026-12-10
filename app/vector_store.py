"""ChromaDB vector storage and ACL-enforced retrieval for ResolveIQ."""

from __future__ import annotations

from typing import Any, Sequence

import chromadb
from chromadb.api import ClientAPI

from app.embeddings import EmbeddingProvider, build_document_embedding_text
from app.schemas import (
    AccessContext,
    KnowledgeDocumentInput,
    RetrievalOutcome,
    RetrievedDocument,
    SearchFilters,
)
from app.security import (
    build_chroma_where_filter,
    is_document_accessible,
    matches_date_range,
)


def _none_to_empty(value: str | None) -> str:
    return value.strip() if value else ""


def _empty_to_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _build_fr07_only_where(filters: SearchFilters | None) -> dict[str, Any] | None:
    """Build metadata-only filter (without ACL) strictly for counting withheld docs."""
    if filters is None:
        return None
    clauses: list[dict[str, Any]] = []
    if filters.application:
        clauses.append({"application": filters.application})
    if filters.affected_service:
        clauses.append({"affected_service": filters.affected_service})
    if filters.category:
        clauses.append({"category": filters.category})
    if filters.environment:
        clauses.append({"environment": filters.environment})
    if filters.assignment_group:
        clauses.append({"assignment_group": filters.assignment_group})
    if filters.status:
        clauses.append({"status": {"$in": filters.status}})
    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


class ChromaVectorStore:
    """Manages ingestion and access-restricted semantic retrieval in ChromaDB."""

    def __init__(
        self,
        embedder: EmbeddingProvider,
        persist_dir: str = "./chroma_db",
        collection_name: str = "resolveiq_knowledge",
        client: ClientAPI | None = None,
    ) -> None:
        self._embedder = embedder
        self._client = client or chromadb.PersistentClient(path=persist_dir)
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def count(self) -> int:
        """Return total number of indexed documents in the collection."""
        return int(self._collection.count())

    def ingest_documents(self, documents: Sequence[KnowledgeDocumentInput]) -> int:
        """Upsert synthetic/de-identified historical tickets and KB articles."""
        if not documents:
            return 0

        ids: list[str] = []
        texts: list[str] = []
        metadatas: list[dict[str, Any]] = []

        for doc in documents:
            ids.append(doc.source_id)
            texts.append(build_document_embedding_text(doc))
            metadatas.append(
                {
                    "source_id": doc.source_id,
                    "source_type": doc.source_type,
                    "title": doc.title,
                    "resolution_text": doc.resolution,
                    "category": _none_to_empty(doc.category),
                    "subcategory": _none_to_empty(doc.subcategory),
                    "affected_service": _none_to_empty(doc.affected_service),
                    "application": _none_to_empty(doc.application),
                    "environment": _none_to_empty(doc.environment),
                    "assignment_group": _none_to_empty(doc.assignment_group),
                    "status": _none_to_empty(doc.status),
                    "created_at": _none_to_empty(doc.created_at),
                    "resolved_at": _none_to_empty(doc.resolved_at),
                    "access_tier": doc.access_tier.strip() or "public",
                    "department": doc.department.strip() or "IT",
                    "is_restricted": bool(doc.is_restricted),
                    "is_synthetic": bool(doc.is_synthetic),
                }
            )

        embeddings = self._embedder.embed_documents(texts)
        self._collection.upsert(
            ids=ids,
            embeddings=embeddings,
            documents=texts,
            metadatas=metadatas,
        )
        return len(ids)

    def retrieve_by_text(
        self,
        query_text: str,
        access_context: AccessContext,
        filters: SearchFilters | None = None,
    ) -> RetrievalOutcome:
        """Embed query_text and retrieve ACL-filtered documents."""
        query_embedding = self._embedder.embed_query(query_text)
        return self.retrieve_by_embedding(
            query_embedding=query_embedding,
            access_context=access_context,
            filters=filters,
        )

    def retrieve_by_embedding(
        self,
        query_embedding: list[float],
        access_context: AccessContext,
        filters: SearchFilters | None = None,
    ) -> RetrievalOutcome:
        """Query ChromaDB enforcing access restrictions and FR-07 metadata filters."""
        total_docs = self.count()
        if total_docs == 0:
            return RetrievalOutcome(documents=[], filtered_out_by_access_count=0)

        top_k = filters.top_k if filters else 5
        has_date_filter = bool(filters and (filters.date_from or filters.date_to))
        fetch_k = min(total_docs, max(top_k * 3, 15) if has_date_filter else max(top_k * 2, top_k))

        where_filter = build_chroma_where_filter(access_context, filters)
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

        authorized_docs: list[RetrievedDocument] = []
        authorized_ids: set[str] = set()

        for doc_id, doc_text, meta, dist in zip(ids_list, docs_list, metas_list, dists_list):
            meta_dict = dict(meta or {})
            # Defense-in-depth ACL verification even after Chroma where-filtering
            if not is_document_accessible(meta_dict, access_context):
                continue

            created_at = _empty_to_none(meta_dict.get("created_at"))
            if filters and not matches_date_range(created_at, filters.date_from, filters.date_to):
                continue

            similarity = max(0.0, min(1.0, 1.0 - float(dist)))
            source_id = str(meta_dict.get("source_id") or doc_id)
            authorized_ids.add(doc_id)
            authorized_docs.append(
                RetrievedDocument(
                    source_id=source_id,
                    source_type=meta_dict.get("source_type", "historical_ticket"),
                    title=str(meta_dict.get("title") or source_id),
                    document_text=str(doc_text or ""),
                    resolution_text=str(meta_dict.get("resolution_text") or ""),
                    similarity_score=round(similarity, 4),
                    category=_empty_to_none(meta_dict.get("category")),
                    affected_service=_empty_to_none(meta_dict.get("affected_service")),
                    application=_empty_to_none(meta_dict.get("application")),
                    status=_empty_to_none(meta_dict.get("status")),
                    environment=_empty_to_none(meta_dict.get("environment")),
                    assignment_group=_empty_to_none(meta_dict.get("assignment_group")),
                    created_at=created_at,
                    resolved_at=_empty_to_none(meta_dict.get("resolved_at")),
                    access_tier=str(meta_dict.get("access_tier") or "public"),
                    department=str(meta_dict.get("department") or "IT"),
                )
            )
            if len(authorized_docs) >= top_k:
                break

        # Compute withheld count using IDs only (never reading restricted payloads)
        fr07_where = _build_fr07_only_where(filters)
        unfiltered = self._collection.query(
            query_embeddings=[query_embedding],
            n_results=min(top_k, total_docs),
            where=fr07_where,
            include=[],
        )
        unfiltered_ids = set((unfiltered.get("ids") or [[]])[0])
        withheld_count = len(unfiltered_ids - authorized_ids)

        return RetrievalOutcome(
            documents=authorized_docs,
            filtered_out_by_access_count=withheld_count,
        )
