"""PostgreSQL citation adapter. No unscoped read or mutation methods."""

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from evidenceos.domain.entities.academic import CitationAuthor
from evidenceos.domain.entities.saved_citation import SavedCitation
from evidenceos.domain.errors import InvalidResearchWorkspace
from evidenceos.infrastructure.db.models import SavedCitationRow


class PostgresSavedCitationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_if_absent(self, citation: SavedCitation) -> bool:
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
            )
            .on_conflict_do_nothing(index_elements=["project_id", "doi"])
            .returning(SavedCitationRow.doi)
        )
        return (await self._session.scalar(statement)) is not None

    async def get(self, project_id: UUID, doi: str) -> SavedCitation | None:
        row = await self._session.get(SavedCitationRow, (project_id, doi))
        return self._to_entity(row) if row is not None else None

    async def list_for_project(
        self, project_id: UUID, *, limit: int = 25
    ) -> list[SavedCitation]:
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
    def _to_entity(row: SavedCitationRow) -> SavedCitation:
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
        )
