"""Authorized, bounded citation library endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from evidenceos.application.use_cases.saved_citations import ProjectCitationLibrary
from evidenceos.domain.entities.access import Principal, ProjectAction
from evidenceos.domain.ports.academic import CitationMetadataProvider
from evidenceos.domain.ports.repositories import UnitOfWorkFactory
from evidenceos.presentation.api.academic_dependencies import get_citation_provider
from evidenceos.presentation.api.access import project_permission
from evidenceos.presentation.api.dependencies import get_uow_factory
from evidenceos.presentation.api.rate_limits import high_cost
from evidenceos.presentation.api.saved_citation_schemas import (
    RefreshCitationRequest,
    SaveCitationRequest,
    SavedCitationResponse,
)
from evidenceos.presentation.api.security import validate_service_credential

router = APIRouter(prefix="/projects/{project_id}/citations", tags=["saved citations"])


@router.get(
    "",
    response_model=list[SavedCitationResponse],
    dependencies=[project_permission(ProjectAction.READ)],
)
async def list_citations(
    project_id: UUID,
    factory: Annotated[UnitOfWorkFactory, Depends(get_uow_factory)],
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> list[SavedCitationResponse]:
    response.headers["Cache-Control"] = "no-store"
    citations = await ProjectCitationLibrary(factory).list(project_id, limit=limit)
    return [SavedCitationResponse.from_entity(citation) for citation in citations]


@router.post(
    "",
    response_model=SavedCitationResponse,
    dependencies=[project_permission(ProjectAction.WRITE), high_cost()],
)
async def save_citation(
    project_id: UUID,
    payload: SaveCitationRequest,
    request: Request,
    factory: Annotated[UnitOfWorkFactory, Depends(get_uow_factory)],
    provider: Annotated[CitationMetadataProvider, Depends(get_citation_provider)],
    actor: Annotated[Principal, Depends(validate_service_credential)],
    response: Response,
) -> SavedCitationResponse:
    response.headers["Cache-Control"] = "no-store"
    citation = await ProjectCitationLibrary(factory).save(
        provider,
        project_id,
        payload.doi,
        payload.expected_title,
        actor=actor,
        request_id=getattr(request.state, "request_id", ""),
    )
    return SavedCitationResponse.from_entity(citation)


@router.delete(
    "",
    status_code=204,
    dependencies=[project_permission(ProjectAction.WRITE)],
)
async def delete_citation(
    project_id: UUID,
    factory: Annotated[UnitOfWorkFactory, Depends(get_uow_factory)],
    doi: Annotated[str, Query(min_length=7, max_length=300)],
) -> Response:
    await ProjectCitationLibrary(factory).delete(project_id, doi)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post(
    "/refresh",
    response_model=SavedCitationResponse,
    dependencies=[project_permission(ProjectAction.WRITE), high_cost()],
)
async def refresh_citation(
    project_id: UUID,
    payload: RefreshCitationRequest,
    request: Request,
    response: Response,
    factory: Annotated[UnitOfWorkFactory, Depends(get_uow_factory)],
    provider: Annotated[CitationMetadataProvider, Depends(get_citation_provider)],
    actor: Annotated[Principal, Depends(validate_service_credential)],
) -> SavedCitationResponse:
    response.headers["Cache-Control"] = "no-store"
    citation = await ProjectCitationLibrary(factory).refresh_revision(
        provider,
        project_id,
        payload.doi,
        payload.expected_title,
        payload.expected_revision,
        payload.expected_verified_at,
        actor,
        getattr(request.state, "request_id", ""),
    )
    return SavedCitationResponse.from_entity(citation)


@router.get(
    "/history",
    response_model=list[SavedCitationResponse],
    dependencies=[project_permission(ProjectAction.READ)],
)
async def citation_history(
    project_id: UUID,
    factory: Annotated[UnitOfWorkFactory, Depends(get_uow_factory)],
    response: Response,
    doi: Annotated[str, Query(min_length=7, max_length=300)],
) -> list[SavedCitationResponse]:
    response.headers["Cache-Control"] = "no-store"
    history = await ProjectCitationLibrary(factory).history(project_id, doi)
    return [SavedCitationResponse.from_entity(citation) for citation in history]
