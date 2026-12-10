"""Sentence-transformer embedding utilities for ResolveIQ."""

from __future__ import annotations

from typing import Protocol, Sequence

from app.schemas import KnowledgeDocumentInput, TicketInput


class EmbeddingProvider(Protocol):
    """Interface for text embedding providers (enables deterministic test fakes)."""

    def embed_query(self, text: str) -> list[float]:
        """Embed a single query string."""
        ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a batch of document strings."""
        ...


class SentenceTransformerEmbedder:
    """Lazy-loading wrapper around Hugging Face sentence-transformers."""

    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2") -> None:
        self.model_name = model_name
        self._model = None

    def _load_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name)
        return self._model

    def warm_up(self) -> None:
        """Eagerly load the underlying SentenceTransformer model."""
        self._load_model()

    def embed_query(self, text: str) -> list[float]:
        """Generate a normalized dense embedding for a single query string."""
        cleaned = text.strip()
        if not cleaned:
            raise ValueError("Cannot embed empty text.")
        model = self._load_model()
        vector = model.encode(cleaned, normalize_embeddings=True)
        return vector.tolist()

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Generate normalized dense embeddings for a sequence of texts."""
        if not texts:
            return []
        cleaned = [t.strip() or " " for t in texts]
        model = self._load_model()
        vectors = model.encode(cleaned, normalize_embeddings=True)
        return [vec.tolist() for vec in vectors]


def build_ticket_embedding_text(ticket: TicketInput) -> str:
    """Build consistent semantic text from incoming ticket fields for FR-02."""
    parts = [f"Title: {ticket.title}", f"Description: {ticket.description}"]
    if ticket.symptoms:
        parts.append(f"Symptoms: {'; '.join(ticket.symptoms)}")
    if ticket.affected_service:
        parts.append(f"Affected Service: {ticket.affected_service}")
    if ticket.application:
        parts.append(f"Application: {ticket.application}")
    return "\n".join(parts)


def build_document_embedding_text(doc: KnowledgeDocumentInput) -> str:
    """Build consistent semantic text from a historical ticket or KB article."""
    parts = [f"Title: {doc.title}", f"Description: {doc.description}"]
    if doc.symptoms:
        parts.append(f"Symptoms: {'; '.join(doc.symptoms)}")
    if doc.affected_service:
        parts.append(f"Affected Service: {doc.affected_service}")
    if doc.application:
        parts.append(f"Application: {doc.application}")
    return "\n".join(parts)
