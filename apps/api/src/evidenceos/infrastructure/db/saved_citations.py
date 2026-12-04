"""PostgreSQL citation adapter. No unscoped read or mutation methods."""

from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from evidenceos.domain.entities.academic import CitationAuthor
from evidenceos.domain.entities.saved_citation import SavedCitation
from evidenceos.domain.errors import (
    CitationRevisionConflict,
    InvalidResearchWorkspace,
    ProjectNotFound,
)
from evidenceos.infrastructure.db.models import (
    ProjectRow,
    SavedCitationRevisionRow,
    SavedCitationRow,
)


class PostgresSavedCitationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_if_absent(self, citation: SavedCitation) -> bool:
        # Serialize inserts for each project to enforce the quota atomically.
        locked = await self._session.scalar(
            select(ProjectRow.id).where(ProjectRow.id == citation.project_id).with_for_update()
        )
        if locked is None:
            raise ProjectNotFound("Project not found")
        if await self.get(citation.project_id, citation.doi) is not None:
            return False
        count = await self._session.scalar(
            select(func.count())
            .select_from(SavedCitationRow)
            .where(SavedCitationRow.project_id == citation.project_id)
        )
        if count is None or count >= 100:
            raise InvalidResearchWorkspace("Project citation limit reached (100)")
        authors = [
            {
                "given_name": author.given_name,
                "family_name": author.family_name,
                "literal_name": author.literal_name,
                "orcid": author.orcid,
            }
            for author in citation.authors
        ]
        statement = (
            insert(SavedCitationRow)
            .values(
                project_id=citation.project_id,
                doi=citation.doi,
                title=citation.title,
                publication_year=citation.publication_year,
                authors=authors,
                verified_at=citation.verified_at,
                publication_type=citation.publication_type,
                journal=citation.journal,
                volume=citation.volume,
                issue=citation.issue,
                pages=citation.pages,
                article_number=citation.article_number,
                revision=citation.revision,
            )
            .on_conflict_do_nothing(index_elements=["project_id", "doi"])
            .returning(SavedCitationRow.doi)
        )
        return (await self._session.scalar(statement)) is not None

    async def get(self, project_id: UUID, doi: str) -> SavedCitation | None:
        row = await self._session.get(SavedCitationRow, (project_id, doi))
        return self._to_entity(row) if row is not None else None

    async def list_for_project(self, project_id: UUID, *, limit: int = 25) -> list[SavedCitation]:
        if not 1 <= limit <= 100:
            raise InvalidResearchWorkspace("Citation list limit must be 1–100")
        rows = await self._session.scalars(
            select(SavedCitationRow)
            .where(SavedCitationRow.project_id == project_id)
            .order_by(SavedCitationRow.verified_at.desc(), SavedCitationRow.doi.asc())
            .limit(limit)
        )
        return [self._to_entity(row) for row in rows]

    async def delete(self, project_id: UUID, doi: str) -> bool:
        statement = (
            delete(SavedCitationRow)
            .where(SavedCitationRow.project_id == project_id, SavedCitationRow.doi == doi)
            .returning(SavedCitationRow.doi)
        )
        return (await self._session.scalar(statement)) is not None

    @staticmethod
    def _to_entity(row: SavedCitationRow | SavedCitationRevisionRow) -> SavedCitation:
        return SavedCitation(
            project_id=row.project_id,
            doi=row.doi,
            title=row.title,
            publication_year=row.publication_year,
            authors=tuple(
                CitationAuthor(
                    given_name=author.get("given_name"),
                    family_name=author.get("family_name"),
                    literal_name=author.get("literal_name"),
                    orcid=author.get("orcid"),
                )
                for author in row.authors
            ),
            verified_at=row.verified_at,
            publication_type=row.publication_type,
            journal=row.journal,
            volume=row.volume,
            issue=row.issue,
            pages=row.pages,
            article_number=row.article_number,
            revision=row.revision,
        )

    async def refresh(self, expected: SavedCitation, candidate: SavedCitation) -> SavedCitation:
        row = await self._session.scalar(
            select(SavedCitationRow)
            .where(
                SavedCitationRow.project_id == expected.project_id,
                SavedCitationRow.doi == expected.doi,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise ProjectNotFound("Citation not found in project")
        current = self._to_entity(row)
        if current != expected:
            raise CitationRevisionConflict("Citation changed concurrently; reload before refresh")
        updated = current.refreshed(candidate)
        if updated == current:
            return current
        self._session.add(
            SavedCitationRevisionRow(
                project_id=row.project_id,
                doi=row.doi,
                revision=row.revision,
                title=row.title,
                publication_year=row.publication_year,
                authors=row.authors,
                verified_at=row.verified_at,
                publication_type=row.publication_type,
                journal=row.journal,
                volume=row.volume,
                issue=row.issue,
                pages=row.pages,
                article_number=row.article_number,
            )
        )
        row.revision = updated.revision
        row.title = updated.title
        row.publication_year = updated.publication_year
        row.authors = [
            {
                "given_name": author.given_name,
                "family_name": author.family_name,
                "literal_name": author.literal_name,
                "orcid": author.orcid,
            }
            for author in updated.authors
        ]
        row.verified_at = updated.verified_at
        row.publication_type = updated.publication_type
        row.journal = updated.journal
        row.volume = updated.volume
        row.issue = updated.issue
        row.pages = updated.pages
        row.article_number = updated.article_number
        await self._session.flush()
        return updated

    async def history(self, project_id: UUID, doi: str) -> list[SavedCitation]:
        rows = await self._session.scalars(
            select(SavedCitationRevisionRow)
            .where(
                SavedCitationRevisionRow.project_id == project_id,
                SavedCitationRevisionRow.doi == doi,
            )
            .order_by(SavedCitationRevisionRow.revision.desc())
            .limit(19)
        )
        return [self._to_entity(row) for row in rows]
