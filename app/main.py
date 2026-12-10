"""FastAPI REST microservice entrypoint for ResolveIQ."""

from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.pipeline import ResolveIQPipeline, VectorStoreUnavailableError
from app.schemas import (
    AnalyzeTicketRequest,
    AnalyzeTicketResponse,
    ErrorDetail,
    ErrorResponse,
    HealthResponse,
    IngestRequest,
    IngestResponse,
    ReadyResponse,
    SearchRequest,
    SearchResponse,
)


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def create_app(
    pipeline: ResolveIQPipeline | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    """Create and configure the ResolveIQ FastAPI application."""
    cfg = settings or get_settings()
    _configure_logging(cfg.log_level)

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        if getattr(app_instance.state, "pipeline", None) is None:
            app_instance.state.pipeline = ResolveIQPipeline(settings=cfg)
        app_instance.state.pipeline.warm_up()
        yield

    service = FastAPI(
        title="ResolveIQ AI Microservice",
        version=cfg.service_version,
        description="Intelligent IT Ticket Analysis and Resolution Assistant AI Microservice",
        lifespan=lifespan,
    )
    if pipeline is not None:
        service.state.pipeline = pipeline
    else:
        service.state.pipeline = None

    def get_pipeline(request: Request) -> ResolveIQPipeline:
        active = getattr(request.app.state, "pipeline", None)
        if active is None:
            active = ResolveIQPipeline(settings=cfg)
            active.warm_up()
            request.app.state.pipeline = active
        return active

    def verify_backend_auth(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> None:
        """Authenticate Express backend calls when AI_SERVICE_API_KEY is configured."""
        if not cfg.has_service_api_key():
            return
        expected = cfg.get_service_api_key()
        candidate = (x_api_key or "").strip()
        if not candidate and authorization and authorization.lower().startswith("bearer "):
            candidate = authorization[7:].strip()
        if not candidate or not hmac.compare_digest(candidate, expected):
            raise HTTPException(
                status_code=401,
                detail="Invalid or missing backend service credentials.",
            )

    @service.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        payload = ErrorResponse(
            error=ErrorDetail(
                code="INVALID_INPUT",
                message="Request payload failed schema validation.",
            )
        )
        return JSONResponse(status_code=422, content=payload.model_dump())

    @service.exception_handler(VectorStoreUnavailableError)
    async def vector_store_error_handler(
        request: Request, exc: VectorStoreUnavailableError
    ) -> JSONResponse:
        payload = ErrorResponse(
            error=ErrorDetail(
                code="VECTOR_STORE_UNAVAILABLE",
                message=str(exc),
            )
        )
        return JSONResponse(status_code=503, content=payload.model_dump())

    @service.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
        code = "UNAUTHORIZED" if exc.status_code == 401 else "HTTP_ERROR"
        payload = ErrorResponse(
            error=ErrorDetail(
                code=code,
                message=str(exc.detail),
            )
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @service.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logging.getLogger(__name__).exception("Unhandled error during request processing")
        payload = ErrorResponse(
            error=ErrorDetail(
                code="INTERNAL_ERROR",
                message="An internal error occurred while processing the request.",
            )
        )
        return JSONResponse(status_code=500, content=payload.model_dump())

    @service.get("/health", response_model=HealthResponse, tags=["System"])
    def get_health(active_pipeline: ResolveIQPipeline = Depends(get_pipeline)) -> HealthResponse:
        return active_pipeline.health()

    @service.get("/ready", response_model=ReadyResponse, tags=["System"])
    def get_ready(active_pipeline: ResolveIQPipeline = Depends(get_pipeline)) -> JSONResponse:
        readiness = active_pipeline.ready()
        if readiness.status != "ready":
            err = ErrorResponse(
                error=ErrorDetail(
                    code="SERVICE_NOT_READY",
                    message="AI service dependencies (embeddings or vector store) are not ready.",
                )
            )
            return JSONResponse(status_code=503, content=err.model_dump())
        return JSONResponse(status_code=200, content=readiness.model_dump())

    @service.post(
        "/analyze",
        response_model=AnalyzeTicketResponse,
        tags=["Analysis"],
        dependencies=[Depends(verify_backend_auth)],
    )
    @service.post(
        f"{cfg.api_prefix}/analyze",
        response_model=AnalyzeTicketResponse,
        tags=["Analysis"],
        dependencies=[Depends(verify_backend_auth)],
    )
    def analyze_ticket(
        request: AnalyzeTicketRequest,
        active_pipeline: ResolveIQPipeline = Depends(get_pipeline),
    ) -> AnalyzeTicketResponse:
        return active_pipeline.analyze(request)

    @service.post(
        f"{cfg.api_prefix}/search",
        response_model=SearchResponse,
        tags=["Knowledge"],
        dependencies=[Depends(verify_backend_auth)],
    )
    def search_knowledge(
        request: SearchRequest,
        active_pipeline: ResolveIQPipeline = Depends(get_pipeline),
    ) -> SearchResponse:
        return active_pipeline.search(request)

    @service.post(
        f"{cfg.api_prefix}/ingest",
        response_model=IngestResponse,
        tags=["Knowledge"],
        dependencies=[Depends(verify_backend_auth)],
    )
    def ingest_knowledge(
        request: IngestRequest,
        active_pipeline: ResolveIQPipeline = Depends(get_pipeline),
    ) -> IngestResponse:
        return active_pipeline.ingest(request)

    return service


app = create_app()
