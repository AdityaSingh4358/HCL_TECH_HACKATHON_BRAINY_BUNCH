"""Tests for ChromaDB ingestion, ACL enforcement, and FR-07 metadata filtering."""

from typing import Sequence
from uuid import uuid4

import chromadb

from app.schemas import AccessContext, KnowledgeDocumentInput, SearchFilters
from app.vector_store import ChromaVectorStore


class FakeEmbedder:
    """Deterministic keyword-angle fake embedder for offline ChromaDB tests."""

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    @staticmethod
    def _vec(text: str) -> list[float]:
        lowered = text.lower()
        return [
            1.0 if "vpn" in lowered else 0.1,
            1.0 if "database" in lowered else 0.1,
            1.0 if "printer" in lowered else 0.1,
        ]


def _sample_docs() -> list[KnowledgeDocumentInput]:
    return [
        KnowledgeDocumentInput(
            source_id="INC-100",
            source_type="historical_ticket",
            title="VPN Error 691 after AD password reset",
            description="Cisco AnyConnect VPN Error 691",
            resolution="Wait for AD-to-RADIUS sync",
            application="Cisco AnyConnect",
            category="Access & Identity",
            environment="Production",
            status="Resolved",
            created_at="2026-12-02T10:00:00Z",
            access_tier="public",
            department="IT",
        ),
        KnowledgeDocumentInput(
            source_id="INC-200",
            source_type="historical_ticket",
            title="VPN admin vault credential leak incident",
            description="VPN root key rotation",
            resolution="Rotate security vault keys",
            application="Cisco AnyConnect",
            category="Access & Identity",
            environment="Production",
            status="Resolved",
            created_at="2026-12-03T10:00:00Z",
            access_tier="restricted_sec",
            department="Security",
            is_restricted=True,
        ),
        KnowledgeDocumentInput(
            source_id="KB-300",
            source_type="knowledge_article",
            title="Database connection pool exhaustion",
            description="Postgres database timeout in staging",
            resolution="Increase pool size and restart service",
            application="BillingDB",
            category="Application",
            environment="Staging",
            status="Approved",
            created_at="2026-11-15T10:00:00Z",
            access_tier="internal_l1",
            department="IT",
        ),
    ]


def test_chroma_acl_enforced_and_restricted_docs_withheld() -> None:
    store = ChromaVectorStore(
        embedder=FakeEmbedder(),
        collection_name=f"test_{uuid4().hex}",
        client=chromadb.EphemeralClient(),
    )
    ingested = store.ingest_documents(_sample_docs())
    assert ingested == 3
    assert store.count() == 3

    l1_ctx = AccessContext(
        user_id="analyst-1",
        role="L1_ANALYST",
        allowed_access_tiers=["public", "internal_l1"],
        allowed_departments=["IT"],
    )
    outcome = store.retrieve_by_text("VPN Error 691", access_context=l1_ctx)
    returned_ids = [d.source_id for d in outcome.documents]
    assert "INC-100" in returned_ids
    assert "INC-200" not in returned_ids
    assert outcome.filtered_out_by_access_count >= 1


def test_fr07_metadata_and_date_filters() -> None:
    store = ChromaVectorStore(
        embedder=FakeEmbedder(),
        collection_name=f"test_{uuid4().hex}",
        client=chromadb.EphemeralClient(),
    )
    store.ingest_documents(_sample_docs())

    ctx = AccessContext(
        allowed_access_tiers=["public", "internal_l1"],
        allowed_departments=["IT"],
    )
    outcome = store.retrieve_by_text(
        "database timeout",
        access_context=ctx,
        filters=SearchFilters(
            environment="Staging",
            date_from="2026-11-01T00:00:00Z",
            date_to="2026-11-30T23:59:59Z",
        ),
    )
    assert [d.source_id for d in outcome.documents] == ["KB-300"]
