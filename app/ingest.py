"""Offline RAG ingestion pipeline using LangChain HuggingFace and ChromaDB."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence

from chromadb.api import ClientAPI
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.dataset_prep import HistoricalTicketRecord, preprocess_historical_records

logger = logging.getLogger(__name__)


class OfflineIngestionResult(BaseModel):
    """Structured summary reported by an offline ingestion run."""

    dataset_path: str
    collection_name: str
    persist_directory: str | None = None
    embedding_model: str
    total_loaded: int = 0
    inserted_count: int = 0
    updated_count: int = 0
    skipped_unchanged_count: int = 0
    batches_processed: int = 0
    collection_count: int = 0
    processing_time_ms: int = 0
    errors: list[str] = Field(default_factory=list)


@lru_cache(maxsize=4)
def get_langchain_embeddings(
    model_name: str = "sentence-transformers/all-MiniLM-L6-v2",
) -> Embeddings:
    """Load and cache HuggingFaceEmbeddings once for reuse across batches and runs."""
    from langchain_huggingface import HuggingFaceEmbeddings

    logger.info("Loading HuggingFaceEmbeddings model=%s", model_name)
    return HuggingFaceEmbeddings(
        model=model_name,
        encode_kwargs={"normalize_embeddings": True},
    )


def load_cleaned_historical_tickets(path: Path) -> list[HistoricalTicketRecord]:
    """Load historical ticket records from JSON and validate/clean via dataset_prep."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "tickets" in raw:
        items = raw["tickets"]
    elif isinstance(raw, dict) and "knowledge_base" in raw:
        items = raw["knowledge_base"]
    elif isinstance(raw, list):
        items = raw
    else:
        raise ValueError(f"Unsupported historical dataset structure in {path}")

    cleaned, report = preprocess_historical_records(items)
    if report.rejected_records > 0:
        logger.warning(
            "Rejected %d invalid records while loading %s",
            report.rejected_records,
            path,
        )
    return cleaned


def build_searchable_document_text(record: HistoricalTicketRecord) -> str:
    """Build searchable page_content from title, description, symptoms, and affected_service."""
    symptoms_text = "; ".join(record.symptoms) if record.symptoms else "None"
    return (
        f"Title: {record.title}\n"
        f"Description: {record.description}\n"
        f"Symptoms: {symptoms_text}\n"
        f"Affected Service: {record.affected_service}"
    )


def compute_record_hash(page_content: str, metadata_fields: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 fingerprint to detect record changes."""
    hashable = {
        "page_content": page_content,
        "resolution": metadata_fields.get("resolution", ""),
        "category": metadata_fields.get("category", ""),
        "subcategory": metadata_fields.get("subcategory", ""),
        "priority": metadata_fields.get("priority", ""),
        "application": metadata_fields.get("application", ""),
        "affected_service": metadata_fields.get("affected_service", ""),
        "environment": metadata_fields.get("environment", ""),
        "assignment_group": metadata_fields.get("assignment_group", ""),
        "access_scope": metadata_fields.get("access_scope", ""),
        "status": metadata_fields.get("status", ""),
    }
    encoded = json.dumps(hashable, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_langchain_document(record: HistoricalTicketRecord) -> Document:
    """Create a LangChain Document with full preserved metadata and content hash."""
    page_content = build_searchable_document_text(record)
    access_scope_list = record.access_scope or ["internal-it"]
    primary_tier = access_scope_list[0]
    is_restricted = any("restricted" in scope.lower() for scope in access_scope_list)

    metadata: dict[str, Any] = {
        "source_id": record.ticket_id,
        "ticket_id": record.ticket_id,
        "source_type": "historical_ticket",
        "title": record.title,
        "symptoms": "; ".join(record.symptoms),
        "resolution": record.resolution,
        "resolution_text": record.resolution,
        "category": record.category.value,
        "subcategory": record.subcategory,
        "priority": record.priority.value,
        "application": record.application,
        "affected_service": record.affected_service,
        "environment": record.environment,
        "assignment_group": record.assignment_group,
        "root_cause": record.root_cause,
        "status": record.status,
        "created_at": record.created_at,
        "resolved_at": record.resolved_at,
        "access_scope": ",".join(access_scope_list),
        "access_tier": primary_tier,
        "department": "Security" if is_restricted else "IT",
        "is_restricted": is_restricted,
        "is_synthetic": bool(record.is_synthetic),
    }
    metadata["content_hash"] = compute_record_hash(page_content, metadata)
    return Document(page_content=page_content, metadata=metadata)


class OfflineIngestionPipeline:
    """Incremental, batch-embedded LangChain + ChromaDB offline ingestion pipeline."""

    def __init__(
        self,
        persist_directory: str | None = "./chroma_db",
        collection_name: str = "resolveiq_knowledge",
        embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2",
        embeddings: Embeddings | None = None,
        client: ClientAPI | None = None,
    ) -> None:
        self.persist_directory = persist_directory
        self.collection_name = collection_name
        self.embedding_model = embedding_model
        # Load embedding model once and reuse across all batches/calls
        self.embeddings: Embeddings = embeddings or get_langchain_embeddings(embedding_model)

        chroma_kwargs: dict[str, Any] = {
            "collection_name": collection_name,
            "embedding_function": self.embeddings,
            "collection_metadata": {"hnsw:space": "cosine"},
        }
        if client is not None:
            chroma_kwargs["client"] = client
        elif persist_directory is not None:
            Path(persist_directory).mkdir(parents=True, exist_ok=True)
            chroma_kwargs["persist_directory"] = persist_directory

        self.vector_store = Chroma(**chroma_kwargs)

    def collection_count(self) -> int:
        """Return current document count in the ChromaDB collection."""
        return int(self.vector_store._collection.count())

    def ingest_records(
        self,
        records: Sequence[HistoricalTicketRecord],
        batch_size: int = 32,
        dataset_path: str = "in-memory",
    ) -> OfflineIngestionResult:
        """Ingest cleaned records in batches, skipping unchanged records and updating modified ones."""
        if batch_size < 1:
            raise ValueError("batch_size must be >= 1.")

        start = time.perf_counter()
        result = OfflineIngestionResult(
            dataset_path=dataset_path,
            collection_name=self.collection_name,
            persist_directory=self.persist_directory,
            embedding_model=self.embedding_model,
            total_loaded=len(records),
        )

        # Deduplicate within input batch by stable ticket_id (latest wins for updates)
        deduped_by_id: dict[str, HistoricalTicketRecord] = {}
        for rec in records:
            deduped_by_id[rec.ticket_id] = rec

        if not deduped_by_id:
            result.collection_count = self.collection_count()
            result.processing_time_ms = int((time.perf_counter() - start) * 1000)
            return result

        candidate_ids = list(deduped_by_id.keys())
        existing_hashes: dict[str, str] = {}
        existing_raw = self.vector_store._collection.get(
            ids=candidate_ids,
            include=["metadatas"],
        )
        for ex_id, ex_meta in zip(
            existing_raw.get("ids") or [],
            existing_raw.get("metadatas") or [],
        ):
            if ex_meta and "content_hash" in ex_meta:
                existing_hashes[ex_id] = str(ex_meta["content_hash"])
            else:
                existing_hashes[ex_id] = ""

        docs_to_upsert: list[Document] = []
        ids_to_upsert: list[str] = []

        for ticket_id, rec in deduped_by_id.items():
            doc = build_langchain_document(rec)
            new_hash = doc.metadata["content_hash"]

            if ticket_id in existing_hashes:
                if existing_hashes[ticket_id] == new_hash:
                    result.skipped_unchanged_count += 1
                    continue
                result.updated_count += 1
            else:
                result.inserted_count += 1

            docs_to_upsert.append(doc)
            ids_to_upsert.append(ticket_id)

        # Generate embeddings and upsert only changed/new records in batches
        for offset in range(0, len(docs_to_upsert), batch_size):
            batch_docs = docs_to_upsert[offset : offset + batch_size]
            batch_ids = ids_to_upsert[offset : offset + batch_size]
            try:
                self.vector_store.add_documents(documents=batch_docs, ids=batch_ids)
                result.batches_processed += 1
            except Exception as exc:
                msg = f"Batch starting at offset {offset} failed: {exc}"
                logger.exception(msg)
                result.errors.append(msg)

        result.collection_count = self.collection_count()
        result.processing_time_ms = int((time.perf_counter() - start) * 1000)
        return result

    def ingest_file(
        self,
        dataset_path: Path,
        batch_size: int = 32,
    ) -> OfflineIngestionResult:
        """Load cleaned historical records from JSON and ingest into ChromaDB."""
        records = load_cleaned_historical_tickets(dataset_path)
        return self.ingest_records(
            records=records,
            batch_size=batch_size,
            dataset_path=str(dataset_path),
        )

    def similarity_search(
        self,
        query: str,
        k: int = 5,
        where_filter: dict[str, Any] | None = None,
    ) -> list[tuple[Document, float]]:
        """Query ChromaDB via LangChain integration returning (Document, distance)."""
        return self.vector_store.similarity_search_with_score(
            query=query,
            k=k,
            filter=where_filter,
        )


def run_cli(argv: Sequence[str] | None = None) -> OfflineIngestionResult:
    """CLI entrypoint for offline RAG ingestion prior to starting FastAPI."""
    parser = argparse.ArgumentParser(
        description="Ingest cleaned historical IT tickets into persistent ChromaDB."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("data/historical_tickets.json"),
        help="Path to cleaned historical tickets JSON file.",
    )
    parser.add_argument(
        "--persist-dir",
        type=str,
        default=None,
        help="Override ChromaDB persistent directory (defaults to CHROMA_PERSIST_DIR).",
    )
    parser.add_argument(
        "--collection",
        type=str,
        default=None,
        help="Override ChromaDB collection name (defaults to CHROMA_COLLECTION_NAME).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=32,
        help="Embedding/upsert batch size.",
    )
    args = parser.parse_args(argv)

    settings: Settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    pipeline = OfflineIngestionPipeline(
        persist_directory=args.persist_dir or settings.chroma_persist_dir,
        collection_name=args.collection or settings.chroma_collection_name,
        embedding_model=settings.embedding_model,
    )
    return pipeline.ingest_file(dataset_path=args.input, batch_size=args.batch_size)


if __name__ == "__main__":
    outcome = run_cli()
    print(outcome.model_dump_json(indent=2))
    if outcome.errors:
        raise SystemExit(1)
