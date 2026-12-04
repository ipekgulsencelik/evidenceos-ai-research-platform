"""Server verification and immutable duplicate semantics."""

from dataclasses import replace
from uuid import uuid4

import pytest

from evidenceos.application.use_cases.saved_citations import SaveVerifiedCitation
from evidenceos.domain.entities.academic import CitationAuthor, CitationMetadata
from evidenceos.domain.errors import InvalidResearchWorkspace
from tests.fakes import FakeSavedCitationRepository

METADATA = CitationMetadata(
    "10.1234/test",
    "Example title",
    2025,
    "https://doi.org/10.1234/test",
    (CitationAuthor(given_name="Ada", family_name="Example"),),
    publication_type="journal-article",
    journal="Example Journal",
    volume="12",
    issue="3",
    pages="e10–e15",
    article_number="1001",
)


class Provider:
    def __init__(self, metadata: CitationMetadata | None = METADATA) -> None:
        self.metadata = metadata

    async def lookup(self, doi: str) -> CitationMetadata | None:
        return self.metadata


@pytest.mark.asyncio
async def test_server_verification_and_project_scoped_duplicate() -> None:
    repo = FakeSavedCitationRepository()
    provider = Provider()
    service = SaveVerifiedCitation(provider, repo)
    first, second = uuid4(), uuid4()
    saved = await service.execute(first, "https://doi.org/10.1234/TEST", "Example title")
    assert saved.journal == "Example Journal"
    assert saved.pages == "e10–e15"
    assert saved.article_number == "1001"
    provider.metadata = replace(METADATA, publication_year=2026, journal="Changed Journal")
    assert await service.execute(first, saved.doi, saved.title) == saved
    other = await service.execute(second, saved.doi, saved.title)
    assert other.publication_year == 2026
    assert other.journal == "Changed Journal"
    assert other.project_id == second
    assert len(repo.items) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "metadata",
    [
        None,
        replace(METADATA, doi="10.1234/other"),
        replace(METADATA, authors=()),
        replace(METADATA, publication_year=0),
        replace(METADATA, volume="x" * 81),
        replace(METADATA, journal=" "),
        replace(METADATA, pages="a\x00b"),
        replace(METADATA, authors=(CitationAuthor(given_name="Ada"),)),
        replace(METADATA, authors=(CitationAuthor(family_name="X" * 501),)),
        replace(METADATA, authors=(CitationAuthor(family_name="A", literal_name="Group"),)),
    ],
)
async def test_rejects_invalid_source_metadata(metadata: CitationMetadata | None) -> None:
    repo = FakeSavedCitationRepository()
    with pytest.raises(InvalidResearchWorkspace):
        await SaveVerifiedCitation(Provider(metadata), repo).execute(
            uuid4(), METADATA.doi, METADATA.title
        )
    assert not repo.items


@pytest.mark.asyncio
@pytest.mark.parametrize("title", ["", "Different title", "Example title.", "X" * 501])
async def test_rejects_nonmatching_or_invalid_title(title: str) -> None:
    repo = FakeSavedCitationRepository()
    with pytest.raises(InvalidResearchWorkspace):
        await SaveVerifiedCitation(Provider(), repo).execute(uuid4(), METADATA.doi, title)
    assert not repo.items


@pytest.mark.asyncio
async def test_revision_refresh_noop_conflict_history_and_limit() -> None:
    from datetime import timedelta

    repo = FakeSavedCitationRepository()
    first = await SaveVerifiedCitation(Provider(), repo).execute(
        uuid4(), METADATA.doi, METADATA.title
    )
    assert first.revision == 1
    later = replace(first, verified_at=first.verified_at + timedelta(seconds=1))
    assert await repo.refresh(first, later) == first
    assert not await repo.history(first.project_id, first.doi)
    second = await repo.refresh(first, replace(later, volume="13"))
    assert second.revision == 2
    assert second.volume == "13"
    assert await repo.history(first.project_id, first.doi) == [first]
    with pytest.raises(InvalidResearchWorkspace, match="concurrently"):
        await repo.refresh(first, later)
    with pytest.raises(InvalidResearchWorkspace, match="identity"):
        second.refreshed(replace(later, project_id=uuid4()))
    with pytest.raises(InvalidResearchWorkspace, match="newer"):
        second.refreshed(replace(first, volume="14"))
    capped = replace(second, revision=20)
    with pytest.raises(InvalidResearchWorkspace, match="limit"):
        capped.refreshed(replace(later, volume="14"))
    assert await repo.delete(first.project_id, first.doi)
    assert not await repo.history(first.project_id, first.doi)
