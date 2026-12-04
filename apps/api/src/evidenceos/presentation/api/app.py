"""Application factory and composition root."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from evidenceos.application.use_cases.document import InvalidDocumentClaim
from evidenceos.application.use_cases.evidence import InvalidEvidenceInput
from evidenceos.domain.errors import (
    AcademicConfigurationError,
    AcademicProviderBusy,
    AcademicProviderCircuitOpen,
    AcademicProviderError,
    CitationRevisionConflict,
    InvalidDoi,
    InvalidMembershipChange,
    InvalidProjectTitle,
    InvalidResearchWorkspace,
    InvalidSearchQuery,
    LiteratureEntryNotFound,
    ProjectNotFound,
)
from evidenceos.infrastructure.config import Settings, get_settings
from evidenceos.infrastructure.oidc import OidcAccessTokenVerifier
from evidenceos.infrastructure.providers.bulkhead import ProviderBulkhead
from evidenceos.infrastructure.providers.circuit_breaker import CircuitBreaker
from evidenceos.infrastructure.providers.groq_evidence import (
    EvidenceProviderFailure,
    EvidenceProviderUnavailable,
)
from evidenceos.infrastructure.providers.isolated_pdf import IsolatedPdfExtractor, PdfParserBusy
from evidenceos.infrastructure.providers.pypdf_document import InvalidPdfDocument, PdfTooLarge
from evidenceos.infrastructure.redis_rate_limits import RedisApiRateLimiter
from evidenceos.presentation.api.access import assert_project_routes_authorized
from evidenceos.presentation.api.body_guard import RequestBodyGuard
from evidenceos.presentation.api.observability import observe_completion, route_group
from evidenceos.presentation.api.rate_limits import enforce_research_rate_limit
from evidenceos.presentation.api.response_guard import ResponseBodyGuard
from evidenceos.presentation.api.routes.academic import router as academic_router
from evidenceos.presentation.api.routes.access import identity_router
from evidenceos.presentation.api.routes.access import router as access_router
from evidenceos.presentation.api.routes.document import router as document_router
from evidenceos.presentation.api.routes.evidence import router as evidence_router
from evidenceos.presentation.api.routes.health import router as health_router
from evidenceos.presentation.api.routes.library import router as library_router
from evidenceos.presentation.api.routes.literature import router as literature_router
from evidenceos.presentation.api.routes.methodology import router as methodology_router
from evidenceos.presentation.api.routes.projects import router as projects_router
from evidenceos.presentation.api.routes.quality import router as quality_router
from evidenceos.presentation.api.routes.saved_citations import router as saved_citations_router
from evidenceos.presentation.api.routes.semantic import router as semantic_router
from evidenceos.presentation.api.routes.workspace import router as workspace_router

# Must equal the set of HTTP methods the API routes use (pinned by a test),
# so a browser client on an allowed origin can call every endpoint.
CORS_ALLOWED_METHODS = ("GET", "POST", "PUT", "DELETE")


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Never accept user-supplied correlation IDs or copy them into logs.
        request_id = str(uuid4())
        request.state.request_id = request_id
        started = perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            observe_completion(
                request_id=request_id,
                method=request.method,
                status_code=500,
                elapsed_ms=int((perf_counter() - started) * 1000),
                group=route_group(request.scope),
            )
            raise
        response.headers["X-Request-ID"] = request_id
        observe_completion(
            request_id=request_id,
            method=request.method,
            status_code=response.status_code,
            elapsed_ms=int((perf_counter() - started) * 1000),
            group=route_group(request.scope),
        )
        return response


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_async_engine(config.database_url, pool_pre_ping=True)
        app.state.session_factory = async_sessionmaker(engine, expire_on_commit=False)
        async with httpx.AsyncClient(timeout=config.research_timeout_seconds) as client:
            app.state.http_client = client
            if config.security_mode == "oidc":
                app.state.oidc_verifier = OidcAccessTokenVerifier(config, client)
            try:
                yield
            finally:
                await engine.dispose()
                if config.rate_limit_enabled:
                    await app.state.rate_limiter.aclose()

    app = FastAPI(
        title="EvidenceOS API",
        description="Evidence-first legal and academic research platform (foundation release)",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if config.app_env != "production" else None,
        redoc_url=None,
    )
    app.state.settings = config
    # One independent circuit per provider, shared by requests in this app.
    app.state.openalex_breaker = CircuitBreaker()
    app.state.crossref_breaker = CircuitBreaker()
    app.state.openalex_bulkhead = ProviderBulkhead(max_in_flight=4)
    app.state.crossref_bulkhead = ProviderBulkhead(max_in_flight=4)
    # One shared extractor, so the concurrency cap applies across all requests.
    app.state.pdf_extractor = IsolatedPdfExtractor(
        timeout_seconds=config.pdf_parse_timeout_seconds,
        max_concurrency=config.pdf_parse_max_concurrency,
        memory_mb=config.pdf_parse_memory_mb,
    )
    if config.rate_limit_enabled:
        app.state.rate_limiter = RedisApiRateLimiter(
            config.rate_limit_redis_url or "", config.rate_limit_redis_password or ""
        )
    # RequestIdMiddleware observes request and response guard rejections.
    app.add_middleware(ResponseBodyGuard)
    app.add_middleware(RequestBodyGuard)
    app.add_middleware(RequestIdMiddleware)
    if config.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=config.cors_origins,
            allow_credentials=False,
            allow_methods=list(CORS_ALLOWED_METHODS),
            allow_headers=["Content-Type", "Authorization"],
        )

    @app.exception_handler(ProjectNotFound)
    async def handle_not_found(request: Request, exc: ProjectNotFound) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(InvalidMembershipChange)
    async def handle_membership_conflict(
        request: Request, exc: InvalidMembershipChange
    ) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(LiteratureEntryNotFound)
    async def handle_missing_literature(
        request: Request, exc: LiteratureEntryNotFound
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(CitationRevisionConflict)
    async def handle_citation_conflict(
        request: Request, exc: CitationRevisionConflict
    ) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={"detail": str(exc)},
            headers={"Cache-Control": "no-store"},
        )

    @app.exception_handler(InvalidResearchWorkspace)
    async def handle_invalid_workspace(
        request: Request, exc: InvalidResearchWorkspace
    ) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(InvalidProjectTitle)
    async def handle_invalid_title(request: Request, exc: InvalidProjectTitle) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(InvalidDoi)
    @app.exception_handler(InvalidSearchQuery)
    async def handle_invalid_academic_input(request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(AcademicConfigurationError)
    async def handle_academic_config(
        request: Request, exc: AcademicConfigurationError
    ) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.exception_handler(AcademicProviderBusy)
    async def handle_provider_busy(request: Request, exc: AcademicProviderBusy) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={"detail": str(exc)},
            headers={"Retry-After": "1", "Cache-Control": "no-store"},
        )

    @app.exception_handler(AcademicProviderCircuitOpen)
    async def handle_open_circuit(
        request: Request, exc: AcademicProviderCircuitOpen
    ) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={"detail": str(exc)},
            headers={"Retry-After": str(exc.retry_after_seconds), "Cache-Control": "no-store"},
        )

    @app.exception_handler(AcademicProviderError)
    async def handle_academic_upstream(
        request: Request, exc: AcademicProviderError
    ) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @app.exception_handler(InvalidEvidenceInput)
    async def handle_invalid_evidence(request: Request, exc: InvalidEvidenceInput) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(EvidenceProviderUnavailable)
    async def handle_missing_model(
        request: Request, exc: EvidenceProviderUnavailable
    ) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.exception_handler(EvidenceProviderFailure)
    async def handle_model_failure(request: Request, exc: EvidenceProviderFailure) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @app.exception_handler(PdfTooLarge)
    async def handle_large_pdf(request: Request, exc: PdfTooLarge) -> JSONResponse:
        return JSONResponse(status_code=413, content={"detail": str(exc)})

    @app.exception_handler(PdfParserBusy)
    async def handle_pdf_busy(request: Request, exc: PdfParserBusy) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={"detail": str(exc)},
            headers={"Retry-After": "5", "Cache-Control": "no-store"},
        )

    @app.exception_handler(InvalidPdfDocument)
    @app.exception_handler(InvalidDocumentClaim)
    async def handle_document_input(request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    # Identity verification and quotas apply to every research route. Routes
    # with a {project_id} additionally declare their own project_permission(...);
    # assert_project_routes_authorized below refuses to start without it.
    authenticated = [Depends(enforce_research_rate_limit)]
    for router in (
        literature_router,
        document_router,
        evidence_router,
        academic_router,
        projects_router,
        workspace_router,
        library_router,
        semantic_router,
        saved_citations_router,
        methodology_router,
        quality_router,
        access_router,
    ):
        app.include_router(router, prefix="/api/v1", dependencies=authenticated)
    app.include_router(identity_router, prefix="/api/v1", dependencies=authenticated)
    # Health probes are deliberately public for container orchestration.
    app.include_router(health_router, prefix="/api/v1")
    assert_project_routes_authorized(app.routes)
    return app


app = create_app()
