"""End-to-end AI service pipeline integrating classification, retrieval, RAG, and validation."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from app.classifier import ClassifierProtocol, GroqTicketClassifier
from app.config import Settings
from app.duplicate_detector import rank_similar_documents
from app.embeddings import EmbeddingProvider, build_ticket_embedding_text
from app.ingest import OfflineIngestionPipeline, get_langchain_embeddings
from app.rag_pipeline import RagPipeline
from app.rag_recommender import GroqRagRecommender, RecommenderProtocol
from app.retriever import SemanticRetriever
from app.schemas import (
    AnalyzeTicketRequest,
    AnalyzeTicketResponse,
    HealthResponse,
    IngestRequest,
    IngestResponse,
    KnowledgeDocumentInput,
    ReadyResponse,
    SearchRequest,
    SearchResponse,
)
from app.security import contains_injection_pattern
from app.validator import validate_and_assess
from app.vector_store import ChromaVectorStore

logger = logging.getLogger(__name__)


class VectorStoreUnavailableError(RuntimeError):
    """Raised when ChromaDB fails or is unreachable during retrieval/ingestion."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class ResolveIQPipeline:
    """Orchestrates all ResolveIQ AI modules for FastAPI endpoints."""

    def __init__(
        self,
        settings: Settings,
        embedder: EmbeddingProvider | None = None,
        vector_store: ChromaVectorStore | None = None,
        classifier: ClassifierProtocol | None = None,
        recommender: RecommenderProtocol | None = None,
        retriever: SemanticRetriever | None = None,
        rag_pipeline: RagPipeline | None = None,
    ) -> None:
        self.settings = settings
        self._embedder = embedder
        self.vector_store = vector_store
        self.classifier: ClassifierProtocol = classifier or GroqTicketClassifier(settings)
        self.recommender = recommender
        self._retriever = retriever
        self._rag_pipeline = rag_pipeline
        self._embeddings_loaded = False

        # If legacy vector_store + embedder were not explicitly injected, wire production
        # LangChain HuggingFace + ChromaDB SemanticRetriever and RagPipeline.
        if self.vector_store is None:
            if self._retriever is None:
                embeddings = get_langchain_embeddings(settings.embedding_model)
                self._embeddings_loaded = True
                self._retriever = SemanticRetriever(
                    settings=settings,
                    embeddings=embeddings,
                )
            else:
                self._embeddings_loaded = True

            if self._rag_pipeline is None:
                self._rag_pipeline = RagPipeline(
                    settings=settings,
                    retriever=self._retriever,
                )
        else:
            self._embeddings_loaded = True
            if self.recommender is None:
                self.recommender = GroqRagRecommender(settings)

    def warm_up(self) -> None:
        """Eagerly load embeddings and verify ChromaDB connectivity at app startup."""
        if self._retriever is not None:
            _ = int(self._retriever._collection.count())
            self._embeddings_loaded = True
        elif self.vector_store is not None:
            _ = self.vector_store.count()
            self._embeddings_loaded = True

    def _collection_count(self) -> int:
        if self._retriever is not None:
            return int(self._retriever._collection.count())
        assert self.vector_store is not None
        return self.vector_store.count()

    def health(self) -> HealthResponse:
        """Return service liveness and configuration summary."""
        try:
            doc_count = self._collection_count()
            store_ready = True
        except Exception:
            doc_count = 0
            store_ready = False

        return HealthResponse(
            status="ok" if store_ready else "degraded",
            service=self.settings.service_name,
            service_version=self.settings.service_version,
            pipeline_version=self.settings.pipeline_version,
            groq_model=self.settings.groq_model,
            embedding_model=self.settings.embedding_model,
            vector_store_ready=store_ready,
            indexed_documents=doc_count,
        )

    def ready(self) -> ReadyResponse:
        """Return readiness state verifying embeddings and ChromaDB connectivity."""
        try:
            doc_count = self._collection_count()
            store_ready = True
        except Exception:
            doc_count = 0
            store_ready = False

        is_ready = self._embeddings_loaded and store_ready
        return ReadyResponse(
            status="ready" if is_ready else "not_ready",
            service=self.settings.service_name,
            pipeline_version=self.settings.pipeline_version,
            embeddings_loaded=self._embeddings_loaded,
            vector_store_ready=store_ready,
            indexed_documents=doc_count,
            groq_configured=self.settings.has_groq_api_key(),
        )

    def ingest(self, request: IngestRequest) -> IngestResponse:
        """Ingest synthetic/de-identified historical tickets into ChromaDB."""
        start = time.perf_counter()
        try:
            if self.vector_store is not None:
                ingested = self.vector_store.ingest_documents(request.documents)
            else:
                assert self._retriever is not None
                from app.dataset_prep import HistoricalTicketRecord
                from app.taxonomy import normalize_category, normalize_priority, normalize_subcategory

                records: list[HistoricalTicketRecord] = []
                for doc in request.documents:
                    cat = normalize_category(doc.category)
                    records.append(
                        HistoricalTicketRecord(
                            ticket_id=doc.source_id,
                            title=doc.title,
                            description=doc.description,
                            symptoms=doc.symptoms,
                            category=cat,
                            subcategory=normalize_subcategory(cat, doc.subcategory or ""),
                            priority=normalize_priority("Medium"),
                            application=doc.application or "Unspecified",
                            affected_service=doc.affected_service or cat.value,
                            environment=doc.environment or "Production",
                            assignment_group=doc.assignment_group or f"{cat.value} Support",
                            root_cause=doc.description,
                            resolution=doc.resolution,
                            status=doc.status,
                            created_at=doc.created_at or "2026-10-01T09:00:00Z",
                            resolved_at=doc.resolved_at or "2026-10-01T11:00:00Z",
                            access_scope=[doc.access_tier] if doc.access_tier else ["public"],
                            is_synthetic=doc.is_synthetic,
                        )
                    )
                offline = OfflineIngestionPipeline(
                    persist_directory=None,
                    collection_name=self._retriever._collection.name,
                    embeddings=self._retriever._embeddings,
                    client=self._retriever._client,
                )
                ingest_res = offline.ingest_records(records)
                if ingest_res.errors:
                    raise VectorStoreUnavailableError("; ".join(ingest_res.errors))
                ingested = ingest_res.inserted_count + ingest_res.updated_count
            total_count = self._collection_count()
        except VectorStoreUnavailableError:
            raise
        except Exception as exc:
            logger.exception("Vector store ingestion failure request_id=%s", request.request_id)
            raise VectorStoreUnavailableError("Vector store ingestion failed.") from exc

        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return IngestResponse(
            request_id=request.request_id,
            ingested_count=ingested,
            collection_count=total_count,
            processing_time_ms=elapsed_ms,
        )

    def search(self, request: SearchRequest) -> SearchResponse:
        """Execute FR-02 / FR-07 semantic search with ACL enforcement."""
        start = time.perf_counter()
        try:
            if self.vector_store is not None:
                outcome = self.vector_store.retrieve_by_text(
                    query_text=request.query,
                    access_context=request.effective_access_context(),
                    filters=request.filters,
                )
                matches = rank_similar_documents(
                    outcome.documents,
                    ticket=None,
                    duplicate_threshold=self.settings.duplicate_similarity_threshold,
                )
                withheld = outcome.filtered_out_by_access_count
            else:
                assert self._retriever is not None
                from app.schemas import TicketInput

                synthetic_query_ticket = TicketInput(
                    ticket_id=request.request_id,
                    title=request.query,
                    description=request.query,
                )
                retrieval = self._retriever.retrieve(
                    ticket=synthetic_query_ticket,
                    access_context=request.effective_access_context(),
                    filters=request.filters,
                )
                matches = [m.to_similar_ticket_match() for m in retrieval.matches]
                withheld = retrieval.filtered_out_by_access_count
        except Exception as exc:
            logger.exception("Vector store search failure request_id=%s", request.request_id)
            raise VectorStoreUnavailableError("Historical vector store search failed.") from exc

        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return SearchResponse(
            request_id=request.request_id,
            results=matches,
            total_returned=len(matches),
            filtered_out_by_access_count=withheld,
            processing_time_ms=elapsed_ms,
        )

    def analyze(self, request: AnalyzeTicketRequest) -> AnalyzeTicketResponse:
        """Execute the 10-step ResolveIQ ticket analysis pipeline."""
        received_at = _utc_now_iso()
        start = time.perf_counter()

        ticket = request.to_ticket_input()
        access_context = request.effective_access_context()

        if contains_injection_pattern(f"{ticket.title}\n{ticket.description}"):
            logger.warning(
                "Potential prompt-injection pattern in ticket request_id=%s ticket_id=%s",
                request.request_id,
                ticket.ticket_id,
            )

        # Step 3: Classify incoming ticket
        classification = self.classifier.classify(ticket)

        # Production path via SemanticRetriever + 3-stage RagPipeline
        if self.vector_store is None:
            assert self._retriever is not None
            assert self._rag_pipeline is not None
            try:
                retrieval = self._retriever.retrieve(
                    ticket=ticket,
                    access_scope=request.access_scope,
                    access_context=access_context,
                    filters=request.filters,
                    predicted_category=classification.category.value,
                )
            except Exception as exc:
                logger.exception(
                    "Vector store retrieval failure request_id=%s ticket_id=%s",
                    request.request_id,
                    ticket.ticket_id,
                )
                raise VectorStoreUnavailableError(
                    "Historical vector store is temporarily unavailable."
                ) from exc

            rag_res = self._rag_pipeline.run(
                ticket=ticket,
                classification=classification,
                access_scope=request.access_scope,
                access_context=access_context,
                filters=request.filters,
                retrieval_result=retrieval,
            )
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            rag_res.processing_time_ms = elapsed_ms
            rag_res.received_at = received_at
            rag_res.completed_at = _utc_now_iso()

            logger.info(
                "Analyzed ticket request_id=%s ticket_id=%s category=%s confidence=%.3f "
                "requires_human_review=%s elapsed_ms=%d",
                request.request_id,
                ticket.ticket_id,
                classification.category.value,
                rag_res.recommendation_confidence,
                rag_res.requires_human_review,
                elapsed_ms,
            )
            return rag_res.to_api_response(
                settings=self.settings,
                request_id=request.request_id,
            )

        # Injected legacy vector_store + recommender path (used by offline eval tests)
        assert self._embedder is not None
        assert self.recommender is not None
        try:
            query_text = build_ticket_embedding_text(ticket)
            query_embedding = self._embedder.embed_query(query_text)
            retrieval_outcome = self.vector_store.retrieve_by_embedding(
                query_embedding=query_embedding,
                access_context=access_context,
                filters=request.filters,
            )
        except Exception as exc:
            logger.exception(
                "Vector store retrieval failure request_id=%s ticket_id=%s",
                request.request_id,
                ticket.ticket_id,
            )
            raise VectorStoreUnavailableError(
                "Historical vector store is temporarily unavailable."
            ) from exc

        similar_tickets = rank_similar_documents(
            retrieval_outcome.documents,
            ticket=ticket,
            duplicate_threshold=self.settings.duplicate_similarity_threshold,
        )
        relevant_docs = [
            doc
            for doc in retrieval_outcome.documents
            if doc.similarity_score >= self.settings.retrieval_similarity_threshold
        ]
        draft = self.recommender.recommend(
            ticket=ticket,
            classification=classification,
            retrieved_docs=relevant_docs,
        )
        recommendations, confidence_assessment = validate_and_assess(
            classification=classification,
            retrieved_docs=retrieval_outcome.documents,
            draft=draft,
            settings=self.settings,
            ticket=ticket,
            access_context=access_context,
        )

        completed_at = _utc_now_iso()
        elapsed_ms = int((time.perf_counter() - start) * 1000)

        return AnalyzeTicketResponse(
            ticket_id=ticket.ticket_id,
            classification=classification,
            similar_tickets=similar_tickets,
            recommendations=recommendations,
            recommendation_confidence=confidence_assessment.overall_confidence,
            requires_human_review=confidence_assessment.requires_human_review,
            escalation_reason=confidence_assessment.escalation_reason,
            processing_time_ms=elapsed_ms,
            model_version=self.settings.groq_model,
            pipeline_version=self.settings.pipeline_version,
            request_id=request.request_id,
            analyst_oversight_required=True,
            fallback_triggered=confidence_assessment.fallback_triggered,
            recommendation_status=confidence_assessment.recommendation_status,
            escalation_path=confidence_assessment.escalation_path,
            clarification_questions=confidence_assessment.clarification_questions,
            received_at=received_at,
            completed_at=completed_at,
            embedding_model=self.settings.embedding_model,
            taxonomy_version=self.settings.taxonomy_version,
            prompt_version=self.settings.prompt_version,
            retrieved_count=len(retrieval_outcome.documents),
            filtered_out_by_access_count=retrieval_outcome.filtered_out_by_access_count,
        )
