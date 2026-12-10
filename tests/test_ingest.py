"""Tests for offline LangChain + HuggingFace + ChromaDB ingestion pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from langchain_core.embeddings import Embeddings

from app.dataset_prep import HistoricalTicketRecord
from app.ingest import (
    OfflineIngestionPipeline,
    build_searchable_document_text,
    get_langchain_embeddings,
)
from app.taxonomy import TicketCategory, TicketPriority


class CountingTopicEmbeddings(Embeddings):
    """Deterministic LangChain Embeddings fake that counts embedding invocations."""

    TOPICS = ("vpn", "809", "dns", "nxdomain", "502", "invoice", "outlook", "password", "database", "pool")

    def __init__(self) -> None:
        self.embed_doc_calls = 0
        self.total_docs_embedded = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.embed_doc_calls += 1
        self.total_docs_embedded += len(texts)
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)

    def _vec(self, text: str) -> list[float]:
        lowered = text.lower()
        return [1.0 if tok in lowered else 0.05 for tok in self.TOPICS]


def _sample_records() -> list[HistoricalTicketRecord]:
    return [
        HistoricalTicketRecord(
            ticket_id="HIST-0001",
            title="Company VPN fails with Error 809 after Windows 11 update",
            description="Endpoint cannot connect to Company VPN after OS patch.",
            symptoms=["Error 809", "IKEv2 timeout"],
            category=TicketCategory.NETWORK,
            subcategory="VPN",
            priority=TicketPriority.MEDIUM,
            application="Company VPN",
            affected_service="Corporate VPN",
            environment="Windows 11",
            assignment_group="Network Operations",
            root_cause="NAT-T registry setting reset by Windows update.",
            resolution="Set AssumeUDPEncapsulationContextOnSendRule=2 and restart IKEEXT.",
            status="Resolved",
            created_at="2026-10-01T09:00:00Z",
            resolved_at="2026-10-01T11:00:00Z",
            access_scope=["internal-it"],
        ),
        HistoricalTicketRecord(
            ticket_id="HIST-0002",
            title="Internal *.corp.internal fails with NXDOMAIN on Floor 4 Wi-Fi",
            description="Wireless clients cannot resolve internal hostnames.",
            symptoms=["DNS_PROBE_FINISHED_NXDOMAIN"],
            category=TicketCategory.NETWORK,
            subcategory="DNS / Firewall",
            priority=TicketPriority.HIGH,
            application="Internal DNS",
            affected_service="Corporate Wi-Fi",
            environment="Campus Floor 4",
            assignment_group="Network Operations",
            root_cause="Stale DHCP DNS option 006.",
            resolution="Update DHCP option 006 to active DNS servers.",
            status="Resolved",
            created_at="2026-10-02T09:00:00Z",
            resolved_at="2026-10-02T11:00:00Z",
            access_scope=["public", "internal-it"],
        ),
        HistoricalTicketRecord(
            ticket_id="HIST-0003",
            title="FinBill returns HTTP 502 on large invoice export",
            description="PDF export fails at 30 seconds.",
            symptoms=["HTTP 502 Bad Gateway"],
            category=TicketCategory.SOFTWARE,
            subcategory="Performance",
            priority=TicketPriority.HIGH,
            application="FinBill Web",
            affected_service="Billing Portal",
            environment="Production",
            assignment_group="L2 Application Support",
            root_cause="Nginx proxy_read_timeout too short.",
            resolution="Increase proxy_read_timeout to 120s.",
            status="Resolved",
            created_at="2026-10-03T09:00:00Z",
            resolved_at="2026-10-03T11:00:00Z",
            access_scope=["internal-it"],
        ),
        HistoricalTicketRecord(
            ticket_id="HIST-0004",
            title="Outlook stuck on Need Password prompt",
            description="Modern Auth dialog flashes blank.",
            symptoms=["Outlook Need Password"],
            category=TicketCategory.EMAIL,
            subcategory="Outlook / Client",
            priority=TicketPriority.MEDIUM,
            application="Microsoft Outlook",
            affected_service="Corporate Email",
            environment="Windows 11",
            assignment_group="Messaging Support",
            root_cause="Corrupted WAM IdentityCache.",
            resolution="Clear IdentityCache and Credential Manager entries.",
            status="Resolved",
            created_at="2026-10-04T09:00:00Z",
            resolved_at="2026-10-04T11:00:00Z",
            access_scope=["public"],
        ),
        HistoricalTicketRecord(
            ticket_id="HIST-0005",
            title="Restricted SOC: VPN HSM key rotation",
            description="Privileged VPN key rotation procedure.",
            symptoms=["Error 809", "Certificate alert"],
            category=TicketCategory.SECURITY,
            subcategory="Certificate / TLS",
            priority=TicketPriority.CRITICAL,
            application="Company VPN",
            affected_service="Security PKI",
            environment="Production",
            assignment_group="Security Operations",
            root_cause="Intermediate key exposure.",
            resolution="Rotate HSM keypair and publish CRL.",
            status="Resolved",
            created_at="2026-10-05T09:00:00Z",
            resolved_at="2026-10-05T11:00:00Z",
            access_scope=["restricted-sec"],
        ),
    ]


def test_searchable_text_contains_required_fields() -> None:
    rec = _sample_records()[0]
    text = build_searchable_document_text(rec)
    assert rec.title in text
    assert rec.description in text
    assert "Error 809" in text
    assert rec.affected_service in text


def test_persistence_deduplication_updates_metadata_and_known_retrieval(tmp_path: Path) -> None:
    persist_dir = str(tmp_path / "chroma_persist")
    collection = f"test_ingest_{uuid4().hex}"
    embedder = CountingTopicEmbeddings()
    records = _sample_records()

    # 1. Initial batch ingestion (batch_size=2 over 5 docs -> 3 batches)
    pipe1 = OfflineIngestionPipeline(
        persist_directory=persist_dir,
        collection_name=collection,
        embeddings=embedder,
    )
    assert pipe1.vector_store._collection.metadata["hnsw:space"] == "cosine"

    res1 = pipe1.ingest_records(records, batch_size=2)
    assert res1.errors == []
    assert res1.inserted_count == 5
    assert res1.updated_count == 0
    assert res1.skipped_unchanged_count == 0
    assert res1.batches_processed == 3
    assert res1.collection_count == 5
    assert embedder.total_docs_embedded == 5

    # 2. Reopen persistent ChromaDB from disk and repeat ingestion -> 0 embeddings regenerated!
    embedder.embed_doc_calls = 0
    embedder.total_docs_embedded = 0
    pipe2 = OfflineIngestionPipeline(
        persist_directory=persist_dir,
        collection_name=collection,
        embeddings=embedder,
    )
    assert pipe2.collection_count() == 5

    res2 = pipe2.ingest_records(records, batch_size=2)
    assert res2.inserted_count == 0
    assert res2.updated_count == 0
    assert res2.skipped_unchanged_count == 5
    assert res2.batches_processed == 0
    assert res2.collection_count == 5
    assert embedder.embed_doc_calls == 0

    # 3. Update 1 record -> only that 1 record is re-embedded and updated
    updated_records = list(records)
    updated_records[0] = updated_records[0].model_copy(
        update={"resolution": "Set AssumeUDPEncapsulationContextOnSendRule=2, reboot, and test IKEv2."}
    )
    res3 = pipe2.ingest_records(updated_records, batch_size=2)
    assert res3.inserted_count == 0
    assert res3.updated_count == 1
    assert res3.skipped_unchanged_count == 4
    assert res3.collection_count == 5
    assert embedder.total_docs_embedded == 1

    # 4. Verify metadata preservation & known-ticket retrieval
    hits = pipe2.similarity_search(
        "Company VPN Error 809 after Windows 11 update",
        k=3,
        where_filter={"access_tier": {"$in": ["internal-it", "public"]}},
    )
    assert len(hits) >= 1
    top_doc, _score = hits[0]
    assert top_doc.metadata["ticket_id"] == "HIST-0001"
    assert top_doc.metadata["source_id"] == "HIST-0001"
    assert "reboot, and test IKEv2" in top_doc.metadata["resolution"]
    assert top_doc.metadata["category"] == "Network"
    assert top_doc.metadata["application"] == "Company VPN"
    assert top_doc.metadata["environment"] == "Windows 11"
    assert top_doc.metadata["assignment_group"] == "Network Operations"
    assert top_doc.metadata["access_scope"] == "internal-it"
    assert all(doc.metadata["ticket_id"] != "HIST-0005" for doc, _ in hits)


def test_ingest_from_json_file_handles_duplicate_ids_and_persists(tmp_path: Path) -> None:
    dataset_file = tmp_path / "hist.json"
    recs = [r.model_dump(mode="json") for r in _sample_records()[:2]]
    recs.append(dict(recs[0]))  # duplicate ticket_id inside input JSON
    dataset_file.write_text(json.dumps({"tickets": recs}), encoding="utf-8")

    pipe = OfflineIngestionPipeline(
        persist_directory=str(tmp_path / "db"),
        collection_name=f"test_file_{uuid4().hex}",
        embeddings=CountingTopicEmbeddings(),
    )
    res = pipe.ingest_file(dataset_file, batch_size=2)
    assert res.total_loaded == 2
    assert res.inserted_count == 2
    assert res.collection_count == 2


def test_embedding_loader_is_cached_and_reused(monkeypatch: Any) -> None:
    created: list[str] = []

    class DummyHF(Embeddings):
        def __init__(self, model: str, encode_kwargs: dict[str, Any] | None = None) -> None:
            created.append(model)

        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [[0.1] for _ in texts]

        def embed_query(self, text: str) -> list[float]:
            return [0.1]

    import langchain_huggingface

    get_langchain_embeddings.cache_clear()
    monkeypatch.setattr(langchain_huggingface, "HuggingFaceEmbeddings", DummyHF)

    first = get_langchain_embeddings("sentence-transformers/all-MiniLM-L6-v2")
    second = get_langchain_embeddings("sentence-transformers/all-MiniLM-L6-v2")
    assert first is second
    assert len(created) == 1
    get_langchain_embeddings.cache_clear()
