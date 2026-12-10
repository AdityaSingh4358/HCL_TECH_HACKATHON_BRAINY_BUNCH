"""Pydantic v2 schemas for the Express <-> FastAPI contract and pipeline DTOs."""

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

from app.taxonomy import TicketCategory, TicketPriority


def _generate_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class TicketInput(BaseModel):
    """Normalized internal ticket representation."""

    ticket_id: str = Field(..., min_length=1, max_length=100)
    title: str = Field(..., min_length=1, max_length=500)
    description: str = Field(..., min_length=1, max_length=10000)
    symptoms: list[str] = Field(default_factory=list)
    affected_service: str | None = Field(default=None, max_length=200)
    application: str | None = Field(default=None, max_length=200)
    environment: str | None = Field(default=None, max_length=100)
    business_impact: str | None = Field(default=None, max_length=1000)
    assignment_group: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default="New", max_length=100)
    created_at: str | None = Field(default=None, max_length=100)

    @field_validator("title", "description", "ticket_id")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank or whitespace only.")
        return stripped

    @field_validator("symptoms")
    @classmethod
    def _clean_symptoms(cls, values: list[str]) -> list[str]:
        return [item.strip() for item in values if item and item.strip()]


class SearchFilters(BaseModel):
    """Optional retrieval metadata filters supporting FR-07."""

    application: str | None = None
    affected_service: str | None = None
    category: str | None = None
    environment: str | None = None
    assignment_group: str | None = None
    status: list[str] | None = None
    date_from: str | None = None
    date_to: str | None = None
    top_k: int = Field(default=5, ge=1, le=25)


class AccessContext(BaseModel):
    """Caller access-control scope enforced during ChromaDB retrieval."""

    user_id: str = Field(default="express-service", min_length=1, max_length=120)
    role: str = Field(default="L1_ANALYST", min_length=1, max_length=100)
    allowed_access_tiers: list[str] = Field(default_factory=lambda: ["public"])
    allowed_departments: list[str] = Field(default_factory=list)


class AnalyzeTicketRequest(BaseModel):
    """Flat request contract from the Express backend for POST /api/v1/analyze."""

    request_id: str = Field(default_factory=lambda: _generate_id("req"))
    ticket_id: str = Field(..., min_length=1, max_length=100)
    title: str = Field(..., min_length=1, max_length=500)
    description: str = Field(..., min_length=1, max_length=10000)
    symptoms: list[str] = Field(default_factory=list)
    application: str | None = Field(default=None, max_length=200)
    affected_service: str | None = Field(default=None, max_length=200)
    environment: str | None = Field(default=None, max_length=100)
    business_impact: str | None = Field(default=None, max_length=1000)
    access_scope: list[str] = Field(default_factory=lambda: ["public"])
    assignment_group: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default="New", max_length=100)
    created_at: str | None = Field(default=None, max_length=100)
    filters: SearchFilters = Field(default_factory=SearchFilters)
    access_context: AccessContext | None = None

    @field_validator("title", "description", "ticket_id")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank or whitespace only.")
        return stripped

    @field_validator("symptoms")
    @classmethod
    def _clean_symptoms(cls, values: list[str]) -> list[str]:
        return [item.strip() for item in values if item and item.strip()]

    @field_validator("access_scope")
    @classmethod
    def _validate_access_scope(cls, values: list[str]) -> list[str]:
        cleaned = [item.strip() for item in values if item and item.strip()]
        if not cleaned:
            raise ValueError("access_scope must contain at least one authorized scope.")
        return cleaned

    def to_ticket_input(self) -> TicketInput:
        """Convert the flat request into a normalized TicketInput DTO."""
        return TicketInput(
            ticket_id=self.ticket_id,
            title=self.title,
            description=self.description,
            symptoms=self.symptoms,
            affected_service=self.affected_service,
            application=self.application,
            environment=self.environment,
            business_impact=self.business_impact,
            assignment_group=self.assignment_group,
            status=self.status,
            created_at=self.created_at,
        )

    def effective_access_context(self) -> AccessContext:
        """Resolve AccessContext from explicit access_context or Express access_scope."""
        if self.access_context is not None:
            return self.access_context
        tiers = self.access_scope if self.access_scope else ["public"]
        return AccessContext(allowed_access_tiers=tiers)


class ClassificationResult(BaseModel):
    """FR-01 ticket classification output."""

    category: TicketCategory
    subcategory: str
    priority: TicketPriority
    confidence: float = Field(..., ge=0.0, le=1.0)
    intent: str | None = None
    rationale: str = ""


class SimilarTicketMatch(BaseModel):
    """FR-02 ranked historical ticket or knowledge match."""

    ticket_id: str
    title: str
    similarity: float = Field(..., ge=0.0, le=1.0)
    is_duplicate_candidate: bool
    source_type: Literal["historical_ticket", "knowledge_article"] = "historical_ticket"
    affected_service: str | None = None
    application: str | None = None
    status: str | None = None
    environment: str | None = None
    assignment_group: str | None = None
    resolved_at: str | None = None
    excerpt: str = ""
    match_reason: str = ""


class EvidenceItem(BaseModel):
    """FR-04 verifiable source reference backing a recommendation."""

    source_ticket_id: str
    excerpt: str
    reason: str
    source_type: Literal["historical_ticket", "knowledge_article"] = "historical_ticket"


class ResolutionRecommendation(BaseModel):
    """FR-03 actionable resolution path with FR-04 evidence."""

    recommendation_id: str = Field(default="REC-000")
    rank: int = Field(default=1, ge=1)
    title: str = ""
    summary: str = ""
    steps: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    requires_analyst_oversight: bool = True


class ConfidenceAssessment(BaseModel):
    """Internal FR-05 confidence evaluation and human escalation assessment."""

    overall_confidence: float = Field(..., ge=0.0, le=1.0)
    recommendation_status: Literal[
        "grounded_recommendation",
        "low_confidence_review",
        "escalate",
    ]
    requires_human_review: bool
    fallback_triggered: bool
    escalation_reason: str | None = None
    escalation_path: str | None = None
    clarification_questions: list[str] = Field(default_factory=list)


class AnalyzeTicketResponse(BaseModel):
    """Finalized response contract for POST /api/v1/analyze."""

    ticket_id: str
    classification: ClassificationResult
    similar_tickets: list[SimilarTicketMatch] = Field(default_factory=list)
    recommendations: list[ResolutionRecommendation] = Field(default_factory=list)
    recommendation_confidence: float = Field(..., ge=0.0, le=1.0)
    requires_human_review: bool
    escalation_reason: str | None = None
    processing_time_ms: int = Field(..., ge=0)
    model_version: str
    pipeline_version: str

    # Additive FR-06 through FR-09 audit & oversight fields
    request_id: str
    analysis_id: str = Field(default_factory=lambda: _generate_id("ana"))
    analyst_oversight_required: bool = True
    fallback_triggered: bool
    recommendation_status: Literal[
        "grounded_recommendation",
        "low_confidence_review",
        "escalate",
    ]
    escalation_path: str | None = None
    clarification_questions: list[str] = Field(default_factory=list)
    received_at: str
    completed_at: str
    embedding_model: str
    taxonomy_version: str
    prompt_version: str
    retrieved_count: int = Field(..., ge=0)
    filtered_out_by_access_count: int = Field(..., ge=0)


class SearchRequest(BaseModel):
    """Request contract for POST /api/v1/search (FR-02 / FR-07)."""

    request_id: str = Field(default_factory=lambda: _generate_id("req"))
    query: str = Field(..., min_length=1, max_length=4000)
    filters: SearchFilters = Field(default_factory=SearchFilters)
    access_scope: list[str] | None = None
    access_context: AccessContext | None = None

    @field_validator("query")
    @classmethod
    def _strip_query(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Search query must not be blank.")
        return stripped

    def effective_access_context(self) -> AccessContext:
        if self.access_context is not None:
            return self.access_context
        tiers = [s.strip() for s in (self.access_scope or []) if s.strip()]
        return AccessContext(allowed_access_tiers=tiers or ["public"])


class SearchResponse(BaseModel):
    """Response contract for POST /api/v1/search."""

    request_id: str
    results: list[SimilarTicketMatch] = Field(default_factory=list)
    total_returned: int = Field(..., ge=0)
    filtered_out_by_access_count: int = Field(..., ge=0)
    processing_time_ms: int = Field(..., ge=0)


class KnowledgeDocumentInput(BaseModel):
    """Synthetic or de-identified historical ticket / KB item for ChromaDB ingestion."""

    source_id: str = Field(..., min_length=1, max_length=100)
    source_type: Literal["historical_ticket", "knowledge_article"]
    title: str = Field(..., min_length=1, max_length=500)
    description: str = Field(..., min_length=1, max_length=10000)
    resolution: str = Field(..., min_length=1, max_length=10000)
    symptoms: list[str] = Field(default_factory=list)
    category: str | None = None
    subcategory: str | None = None
    affected_service: str | None = None
    application: str | None = None
    environment: str | None = None
    assignment_group: str | None = None
    status: str = "Resolved"
    created_at: str | None = None
    resolved_at: str | None = None
    access_tier: str = "public"
    department: str = "IT"
    is_restricted: bool = False
    is_synthetic: bool = True


class IngestRequest(BaseModel):
    """Request contract for POST /api/v1/ingest."""

    request_id: str = Field(default_factory=lambda: _generate_id("req"))
    documents: list[KnowledgeDocumentInput] = Field(..., min_length=1)


class IngestResponse(BaseModel):
    """Response contract for POST /api/v1/ingest."""

    request_id: str
    ingested_count: int = Field(..., ge=0)
    collection_count: int = Field(..., ge=0)
    processing_time_ms: int = Field(..., ge=0)


class HealthResponse(BaseModel):
    """Response contract for GET /health."""

    status: Literal["ok", "degraded"]
    service: str
    service_version: str
    pipeline_version: str
    groq_model: str
    embedding_model: str
    vector_store_ready: bool
    indexed_documents: int = Field(..., ge=0)


class ReadyResponse(BaseModel):
    """Response contract for GET /ready."""

    status: Literal["ready", "not_ready"]
    service: str
    pipeline_version: str
    embeddings_loaded: bool
    vector_store_ready: bool
    indexed_documents: int = Field(..., ge=0)
    groq_configured: bool


class ErrorDetail(BaseModel):
    """Standard error detail payload."""

    code: str
    message: str
    request_id: str | None = None
    timestamp: str = Field(default_factory=_utc_now_iso)


class ErrorResponse(BaseModel):
    """Standard error envelope returned on 4xx/5xx responses."""

    error: ErrorDetail


# --- Internal Pipeline DTOs ---


class RetrievedDocument(BaseModel):
    """Internal representation of a ChromaDB retrieved document with scores."""

    source_id: str
    source_type: Literal["historical_ticket", "knowledge_article"]
    title: str
    document_text: str
    resolution_text: str
    similarity_score: float = Field(..., ge=0.0, le=1.0)
    category: str | None = None
    affected_service: str | None = None
    application: str | None = None
    status: str | None = None
    environment: str | None = None
    assignment_group: str | None = None
    created_at: str | None = None
    resolved_at: str | None = None
    access_tier: str = "public"
    department: str = "IT"


class RetrievalOutcome(BaseModel):
    """Result from vector store retrieval including access-filtered counts."""

    documents: list[RetrievedDocument] = Field(default_factory=list)
    filtered_out_by_access_count: int = Field(default=0, ge=0)


class GeneratedRecommendationDraft(BaseModel):
    """Intermediate LLM output before programmatic grounding validation."""

    recommendations: list[ResolutionRecommendation] = Field(default_factory=list)
    clarification_questions: list[str] = Field(default_factory=list)
    evidence_conflict_detected: bool = False
    conflict_summary: str | None = None
