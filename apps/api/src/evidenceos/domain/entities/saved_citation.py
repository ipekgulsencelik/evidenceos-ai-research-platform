"""Server-verified bibliographic identity, not scientific claim evidence."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from uuid import UUID

from evidenceos.domain.entities.academic import CitationAuthor, CitationCheck, CitationStatus
from evidenceos.domain.errors import CitationRevisionConflict, InvalidResearchWorkspace


@dataclass(frozen=True, slots=True)
class SavedCitation:
    project_id: UUID
    doi: str
    title: str
    publication_year: int | None
    authors: tuple[CitationAuthor, ...]
    verified_at: datetime
    publication_type: str | None = None
    journal: str | None = None
    volume: str | None = None
    issue: str | None = None
    pages: str | None = None
    article_number: str | None = None
    revision: int = 1

    def refreshed(self, candidate: "SavedCitation") -> "SavedCitation":
        """A source snapshot changes only through an explicit, bounded refresh."""
        if (self.project_id, self.doi) != (candidate.project_id, candidate.doi):
            raise InvalidResearchWorkspace("Citation identity cannot change")
        if replace(candidate, verified_at=self.verified_at, revision=self.revision) == self:
            return self
        if self.revision >= 20:
            raise CitationRevisionConflict("Citation revision limit reached (20)")
        if candidate.verified_at <= self.verified_at:
            raise CitationRevisionConflict("Refresh verification must be newer")
        return replace(candidate, revision=self.revision + 1)

    @classmethod
    def from_verified(cls, project_id: UUID, check: CitationCheck) -> "SavedCitation":
        metadata = check.metadata
        authors = check.crossref_authors
        if (
            check.status is not CitationStatus.VERIFIED
            or metadata is None
            or metadata.doi != check.doi
            or not authors
            or len(authors) > 1000
            or authors != metadata.authors
        ):
            raise InvalidResearchWorkspace("Strict Crossref identity verification required")
        if not metadata.title.strip() or len(metadata.title) > 500:
            raise InvalidResearchWorkspace("Citation title exceeds storage constraints")
        if metadata.publication_year is not None and not 1 <= metadata.publication_year <= 9999:
            raise InvalidResearchWorkspace("Invalid citation publication year")
        for author in authors:
            if any(
                len(value) > 500
                for value in (
                    author.given_name,
                    author.family_name,
                    author.literal_name,
                    author.orcid,
                )
                if value is not None
            ):
                raise InvalidResearchWorkspace("Citation author field exceeds storage constraints")
            if author.literal_name and author.literal_name.strip():
                if author.given_name or author.family_name:
                    raise InvalidResearchWorkspace("Ambiguous citation author")
            elif not author.family_name or not author.family_name.strip():
                raise InvalidResearchWorkspace("Missing citation author family name")
        for value, maximum in (
            (metadata.publication_type, 80),
            (metadata.journal, 500),
            (metadata.volume, 80),
            (metadata.issue, 80),
            (metadata.pages, 160),
            (metadata.article_number, 80),
        ):
            if value is not None and (
                not value.strip() or len(value) > maximum or any(ord(c) < 32 for c in value)
            ):
                raise InvalidResearchWorkspace("Invalid bibliographic metadata field")
        return cls(
            project_id,
            check.doi,
            metadata.title,
            metadata.publication_year,
            authors,
            datetime.now(UTC),
            publication_type=metadata.publication_type,
            journal=metadata.journal,
            volume=metadata.volume,
            issue=metadata.issue,
            pages=metadata.pages,
            article_number=metadata.article_number,
        )
