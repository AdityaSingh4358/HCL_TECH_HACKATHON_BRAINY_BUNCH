"""Tests for embedding text builders and SentenceTransformerEmbedder."""

from unittest.mock import MagicMock

import numpy as np
import pytest

from app.embeddings import (
    SentenceTransformerEmbedder,
    build_document_embedding_text,
    build_ticket_embedding_text,
)
from app.schemas import KnowledgeDocumentInput, TicketInput


def test_build_ticket_and_document_embedding_text() -> None:
    ticket = TicketInput(
        ticket_id="INC-10",
        title="VPN Error 691",
        description="Auth failed after AD reset",
        symptoms=["Error 691", "Timeout"],
        affected_service="Corporate VPN",
        application="Cisco AnyConnect",
    )
    text = build_ticket_embedding_text(ticket)
    assert "VPN Error 691" in text
    assert "Error 691; Timeout" in text
    assert "Corporate VPN" in text

    doc = KnowledgeDocumentInput(
        source_id="INC-05",
        source_type="historical_ticket",
        title="VPN Error 691",
        description="Auth failed",
        resolution="Wait for RADIUS sync",
        affected_service="Corporate VPN",
    )
    doc_text = build_document_embedding_text(doc)
    assert "VPN Error 691" in doc_text
    assert "Corporate VPN" in doc_text


def test_embedder_uses_lazy_model_and_normalizes(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_model = MagicMock()
    fake_model.encode.side_effect = lambda inp, normalize_embeddings=True: (
        np.array([0.6, 0.8])
        if isinstance(inp, str)
        else np.array([[0.6, 0.8], [1.0, 0.0]])
    )

    embedder = SentenceTransformerEmbedder("sentence-transformers/all-MiniLM-L6-v2")
    embedder._model = fake_model

    q_vec = embedder.embed_query("VPN failure")
    assert q_vec == pytest.approx([0.6, 0.8])
    d_vecs = embedder.embed_documents(["doc one", "doc two"])
    assert len(d_vecs) == 2
    assert embedder.embed_documents([]) == []


def test_embed_empty_query_raises() -> None:
    embedder = SentenceTransformerEmbedder()
    with pytest.raises(ValueError, match="empty"):
        embedder.embed_query("   ")
