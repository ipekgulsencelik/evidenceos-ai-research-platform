"""Revalidate bibliographic identity on the server before any persistence."""

import builtins
from datetime import datetime
from uuid import UUID

from evidenceos.application.use_cases.academic import VerifyCitation
from evidenceos.domain.entities.academic import normalize_doi
from evidenceos.domain.entities.access import (
    AccessDecisionEvent,
    Principal,
    ProjectAction,
    role_allows,
)
from evidenceos.domain.entities.saved_citation import SavedCitation
from evidenceos.domain.errors import (
    CitationRevisionConflict,
    InvalidResearchWorkspace,
    ProjectNotFound,
)
from evidenceos.domain.ports.academic import CitationMetadataProvider
from evidenceos.domain.ports.repositories import UnitOfWorkFactory
from evidenceos.domain.ports.saved_citations import SavedCitationRepository


async def verify_snapshot(
    provider: CitationMetadataProvider, project_id: UUID, doi: str, expected_title: str
) -> SavedCitation:
    if not expected_title.strip() or len(expected_title) > 500:
        raise InvalidResearchWorkspace("An explicit title of up to 500 characters is required")
    check = await VerifyCitation(provider).execute(doi, expected_title)
    return SavedCitation.from_verified(project_id, check)


async def persist_snapshot(
    repository: SavedCitationRepository, citation: SavedCitation
) -> SavedCitation:
    if await repository.add_if_absent(citation):
        return citation
    existing = await repository.get(citation.project_id, citation.doi)
    if existing is None:
        raise InvalidResearchWorkspace("Citation changed concurrently; retry")
    return existing


class SaveVerifiedCitation:
    def __init__(
        self, provider: CitationMetadataProvider, repository: SavedCitationRepository
    ) -> None:
        self._provider = provider
        self._repository = repository

    async def execute(self, project_id: UUID, doi: str, expected_title: str) -> SavedCitation:
        citation = await verify_snapshot(self._provider, project_id, doi, expected_title)
        return await persist_snapshot(self._repository, citation)


class ProjectCitationLibrary:
    """Transaction-aware operations; project permission enforced at HTTP boundary."""

    def __init__(self, factory: UnitOfWorkFactory) -> None:
        self._factory = factory

    async def save(
        self, provider: CitationMetadataProvider, project_id: UUID, doi: str, expected_title: str
    ) -> SavedCitation:
        # Confirm existence before provider access; release DB session during network I/O.
        async with self._factory() as uow:
            if await uow.projects.get(project_id) is None:
                raise ProjectNotFound("Project not found")
        snapshot = await verify_snapshot(provider, project_id, doi, expected_title)
        async with self._factory() as uow:
            saved = await persist_snapshot(uow.saved_citations, snapshot)
            await uow.commit()
            return saved

    async def list(self, project_id: UUID, *, limit: int = 25) -> list[SavedCitation]:
        async with self._factory() as uow:
            if await uow.projects.get(project_id) is None:
                raise ProjectNotFound("Project not found")
            return await uow.saved_citations.list_for_project(project_id, limit=limit)

    async def delete(self, project_id: UUID, doi: str) -> None:
        normalized = normalize_doi(doi)
        async with self._factory() as uow:
            if not await uow.saved_citations.delete(project_id, normalized):
                raise ProjectNotFound("Citation not found in project")
            await uow.commit()

    async def refresh(
        self,
        provider: CitationMetadataProvider,
        expected: SavedCitation,
        expected_title: str,
        *,
        actor: Principal | None = None,
        request_id: str = "",
    ) -> SavedCitation:
        """Reverify outside the transaction; recheck access before writing when exposed."""
        async with self._factory() as uow:
            current = await uow.saved_citations.get(expected.project_id, expected.doi)
            if current is None:
                raise ProjectNotFound("Citation not found in project")
            if current != expected:
                raise CitationRevisionConflict(
                    "Citation changed concurrently; reload before refresh"
                )
        candidate = await verify_snapshot(
            provider, expected.project_id, expected.doi, expected_title
        )
        async with self._factory() as uow:
            if actor is not None:
                role = (
                    None
                    if actor.is_operator
                    else await uow.memberships.role_for(
                        expected.project_id, actor.key, for_update=True
                    )
                )
                allowed = actor.is_operator or role_allows(role, ProjectAction.WRITE)
                await uow.access_audit.append(
                    AccessDecisionEvent.create(
                        actor.key,
                        expected.project_id,
                        "citation.refresh",
                        "allowed" if allowed else "denied",
                        request_id,
                    )
                )
                if not allowed:
                    await uow.commit()
                    raise ProjectNotFound("Project not found")
            refreshed = await uow.saved_citations.refresh(expected, candidate)
            await uow.commit()
            return refreshed

    async def refresh_revision(
        self,
        provider: CitationMetadataProvider,
        project_id: UUID,
        doi: str,
        expected_title: str,
        expected_revision: int,
        expected_verified_at: datetime,
        actor: Principal,
        request_id: str = "",
    ) -> SavedCitation:
        normalized = normalize_doi(doi)
        async with self._factory() as uow:
            current = await uow.saved_citations.get(project_id, normalized)
            if current is None:
                raise ProjectNotFound("Citation not found in project")
            if current.revision != expected_revision or current.verified_at != expected_verified_at:
                raise CitationRevisionConflict("Citation changed; reload before refresh")
        return await self.refresh(
            provider, current, expected_title, actor=actor, request_id=request_id
        )

    # `list` is a method of this class from here on; name the builtin type explicitly.
    async def history(self, project_id: UUID, doi: str) -> builtins.list[SavedCitation]:
        normalized = normalize_doi(doi)
        async with self._factory() as uow:
            if await uow.saved_citations.get(project_id, normalized) is None:
                raise ProjectNotFound("Citation not found in project")
            return await uow.saved_citations.history(project_id, normalized)
