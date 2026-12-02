"""Test use-case semantics, provider behavior, and API wiring without live calls."""

from collections.abc import Iterator
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient

from evidenceos.application.use_cases.academic import SearchAcademicWorks, VerifyCitation
from evidenceos.domain.entities.academic import (
    AcademicWork,
    CitationMetadata,
    CitationStatus,
    normalize_doi,
)
from evidenceos.domain.errors import AcademicConfigurationError, AcademicProviderError, InvalidDoi
from evidenceos.infrastructure.config import Settings
from evidenceos.infrastructure.providers.crossref import CrossrefCitationAdapter
from evidenceos.infrastructure.providers.openalex import OpenAlexSearchAdapter
from evidenceos.presentation.api.academic_dependencies import (
    get_citation_provider,
    get_search_provider,
)
from evidenceos.presentation.api.app import create_app


class FakeAcademicSearch:
    def __init__(self) -> None:
        self.seen: tuple[str, int] | None = None

    async def search(self, query: str, limit: int) -> tuple[AcademicWork, ...]:
        self.seen = (query, limit)
        return (
            AcademicWork(
                "https://openalex.org/W1",
                "Study",
                None,
                2025,
                (),
                "https://openalex.org/W1",
            ),
        )


class FakeCitationLookup:
    def __init__(self, title: str | None) -> None:
        self.title = title

    async def lookup(self, doi: str) -> CitationMetadata | None:
        if self.title is None:
            return None
        return CitationMetadata(doi, self.title, 2024, f"https://doi.org/{doi}")


@pytest.mark.asyncio
async def test_search_use_case_normalizes_query() -> None:
    provider = FakeAcademicSearch()
    results = await SearchAcademicWorks(provider).execute("  artificial  intelligence ", 5)
    assert provider.seen == ("artificial intelligence", 5)
    assert len(results) == 1


@pytest.mark.asyncio
async def test_citation_verification_distinguishes_not_found_title_and_valid() -> None:
    yes = await VerifyCitation(FakeCitationLookup("AI research: a review")).execute(
        "https://doi.org/10.1234/ABC", "ai research a review"
    )
    assert yes.status is CitationStatus.VERIFIED
    assert yes.doi == "10.1234/abc"
    no = await VerifyCitation(FakeCitationLookup("A different study")).execute(
        "10.1234/abc", "My target title"
    )
    assert no.status is CitationStatus.TITLE_MISMATCH
    missing = await VerifyCitation(FakeCitationLookup(None)).execute("10.1234/abc")
    assert missing.status is CitationStatus.NOT_FOUND_IN_CROSSREF


@pytest.mark.parametrize(
    "value",
    [
        "",
        "not-a-doi",
        "10.123/foo",
        "https://example.com/10.1234/abc",
        "10.1234/hello world",
    ],
)
def test_rejects_bad_doi(value: str) -> None:
    with pytest.raises(InvalidDoi):
        normalize_doi(value)


@pytest.mark.asyncio
async def test_openalex_normalizes_metadata_and_includes_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["api_key"] == "test-key"
        assert request.url.params["search"] == "AI eating"
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "https://openalex.org/W1",
                        "title": "A study",
                        "doi": "https://doi.org/10.1000/XYZ",
                        "publication_year": 2024,
                        "authorships": [{"author": {"display_name": "J. Doe"}}],
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        works = await OpenAlexSearchAdapter(client, "test-key").search("AI eating", 3)
    assert works[0].doi == "10.1000/xyz"
    assert works[0].authors == ("J. Doe",)


@pytest.mark.asyncio
async def test_openalex_without_key_is_configuration_error() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(AcademicConfigurationError):
            await OpenAlexSearchAdapter(client, None).search("query", 5)


@pytest.mark.asyncio
async def test_openalex_upstream_failure_is_not_empty_result() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(429))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(AcademicProviderError):
            await OpenAlexSearchAdapter(client, "test-key").search("query", 5)


@pytest.mark.asyncio
async def test_crossref_lookup_not_found_and_metadata() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["mailto"] == "research@example.org"
        assert request.url.path.endswith(("10.1000%2Fxyz", "10.1000/xyz"))
        return httpx.Response(
            200,
            json={
                "message": {
                    "title": ["Example paper"],
                    "published": {"date-parts": [[2023, 3]]},
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        metadata = await CrossrefCitationAdapter(client, "research@example.org").lookup(
            "10.1000/xyz"
        )
    assert metadata is not None and metadata.publication_year == 2023
    transport = httpx.MockTransport(lambda request: httpx.Response(404))
    async with httpx.AsyncClient(transport=transport) as client:
        assert await CrossrefCitationAdapter(client).lookup("10.1000/xyz") is None


@pytest.mark.asyncio
async def test_crossref_rejects_invalid_upstream_payload() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={}))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(AcademicProviderError):
            await CrossrefCitationAdapter(client).lookup("10.1000/xyz")


@pytest.fixture
def academic_client() -> Iterator[TestClient]:
    app = create_app(
        Settings(app_env="test", database_url="postgresql+asyncpg://u:p@localhost:5432/test")
    )
    app.dependency_overrides[get_search_provider] = FakeAcademicSearch
    app.dependency_overrides[get_citation_provider] = lambda: FakeCitationLookup("A study")
    client = TestClient(app)
    try:
        yield client
    finally:
        client.close()
        app.dependency_overrides.clear()


def test_search_api(academic_client: TestClient) -> None:
    response = academic_client.get(
        "/api/v1/academic/works", params={"query": "AI research", "limit": 2}
    )
    assert response.status_code == 200
    assert response.json()[0]["title"] == "Study"
    assert UUID(response.headers["X-Request-ID"])


def test_invalid_search_api(academic_client: TestClient) -> None:
    too_short = academic_client.get("/api/v1/academic/works", params={"query": "x"})
    too_many = academic_client.get(
        "/api/v1/academic/works", params={"query": "some topic", "limit": 200}
    )
    assert too_short.status_code == 422
    assert too_many.status_code == 422


def test_citation_api(academic_client: TestClient) -> None:
    response = academic_client.post(
        "/api/v1/academic/citations/verify",
        json={"doi": "10.1000/X", "expected_title": "A study"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "verified"


def test_invalid_doi_api(academic_client: TestClient) -> None:
    response = academic_client.post(
        "/api/v1/academic/citations/verify", json={"doi": "invalid-doi"}
    )
    assert response.status_code == 422


def test_openalex_bibliographic_metadata() -> None:
    work = OpenAlexSearchAdapter._parse_work(
        {
            "id": "https://openalex.org/W2",
            "title": "Example",
            "type": "article",
            "primary_location": {"source": {"type": "journal", "display_name": "Example Journal"}},
            "biblio": {"volume": "12", "issue": "3", "first_page": "e10", "last_page": "e15"},
        }
    )
    assert work is not None
    assert work.publication_type == "article"
    assert work.journal == "Example Journal"
    assert (work.volume, work.issue, work.first_page, work.last_page) == ("12", "3", "e10", "e15")


def test_openalex_missing_or_malformed_bibliographic_metadata() -> None:
    work = OpenAlexSearchAdapter._parse_work(
        {
            "id": "https://openalex.org/W3",
            "title": "Example",
            "type": [],
            "primary_location": {"source": {"type": "repository", "display_name": "Archive"}},
            "biblio": {"volume": 3, "issue": " ", "first_page": "x" * 81},
        }
    )
    assert work is not None
    assert work.publication_type is None
    assert work.journal is None
    assert work.volume is None
    assert work.issue is None
    assert work.first_page is None
    assert work.last_page is None


def test_openalex_preserves_author_identity_without_guessing_names() -> None:
    work = OpenAlexSearchAdapter._parse_work(
        {
            "id": "https://openalex.org/W4",
            "title": "Example",
            "authorships": [
                {
                    "author": {
                        "display_name": "  Ada Example  ",
                        "id": "https://openalex.org/A1",
                        "orcid": "https://orcid.org/0000-0002-1825-0097",
                    }
                },
                {"author": {"display_name": "Research Group", "orcid": 42}},
                {"author": {"display_name": ""}},
                None,
            ],
        }
    )
    assert work is not None
    assert work.authors == ("Ada Example", "Research Group")
    assert work.author_details[0].source_id == "https://openalex.org/A1"
    assert work.author_details[0].orcid == "https://orcid.org/0000-0002-1825-0097"
    assert work.author_details[1].orcid is None
    assert len(work.author_details) == 2


@pytest.mark.parametrize(
    ("expected_title", "reported_doi", "expected_count"),
    [
        ("A study", "10.1000/XYZ", 2),
        ("  A STUDY  ", "10.1000/xyz", 2),
        ("A study.", "10.1000/xyz", 0),
        ("Other study", "10.1000/xyz", 0),
        (None, "10.1000/xyz", 0),
        ("A study", None, 0),
    ],
)
@pytest.mark.asyncio
async def test_crossref_author_enrichment_requires_consistent_metadata(
    expected_title: str | None, reported_doi: str | None, expected_count: int
) -> None:
    message = {
        "DOI": reported_doi,
        "title": ["A study"],
        "author": [
            {"given": "Ada", "family": "Example", "ORCID": "https://orcid.org/example"},
            {"name": "Research Group"},
        ],
    }
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"message": message}))
    async with httpx.AsyncClient(transport=transport) as client:
        check = await VerifyCitation(CrossrefCitationAdapter(client)).execute(
            "10.1000/xyz", expected_title
        )
    assert len(check.crossref_authors) == expected_count
    if expected_count:
        assert check.crossref_authors[0].given_name == "Ada"
        assert check.crossref_authors[0].family_name == "Example"
        assert check.crossref_authors[1].literal_name == "Research Group"


@pytest.mark.parametrize("reported_doi", ["10.1000/other", "not-a-doi", 123])
@pytest.mark.asyncio
async def test_crossref_rejects_inconsistent_reported_doi(reported_doi: object) -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, json={"message": {"DOI": reported_doi, "title": ["A study"]}}
        )
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(AcademicProviderError):
            await CrossrefCitationAdapter(client).lookup("10.1000/xyz")


@pytest.mark.asyncio
async def test_crossref_does_not_export_partial_author_list() -> None:
    message = {
        "DOI": "10.1000/xyz",
        "title": ["A study"],
        "author": [{"given": "Ada", "family": "Example"}, {"given": "Unknown"}],
    }
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"message": message}))
    async with httpx.AsyncClient(transport=transport) as client:
        check = await VerifyCitation(CrossrefCitationAdapter(client)).execute(
            "10.1000/xyz", "A study"
        )
    assert check.status is CitationStatus.VERIFIED
    assert not check.crossref_authors


@pytest.mark.parametrize(
    ("reported_doi", "kind", "expected_journal"),
    [
        ("10.1000/xyz", "journal-article", "Example Journal"),
        ("10.1000/xyz", "book-chapter", None),
        (None, "journal-article", None),
    ],
)
@pytest.mark.asyncio
async def test_crossref_bibliographic_metadata(
    reported_doi: str | None, kind: str, expected_journal: str | None
) -> None:
    message = {
        "DOI": reported_doi,
        "title": ["A study"],
        "type": kind,
        "container-title": [" Example Journal "],
        "volume": "12",
        "issue": "3",
        "page": "e10–e15",
        "article-number": "1001",
        "author": [{"given": "Ada", "family": "Example"}],
    }
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"message": message}))
    async with httpx.AsyncClient(transport=transport) as client:
        result = await CrossrefCitationAdapter(client).lookup("10.1000/xyz")
    assert result is not None
    assert result.journal == expected_journal
    assert result.publication_type == (kind if reported_doi else None)
    assert result.volume == ("12" if reported_doi else None)
    assert result.issue == ("3" if reported_doi else None)
    assert result.pages == ("e10–e15" if reported_doi else None)
    assert result.article_number == ("1001" if reported_doi else None)


@pytest.mark.asyncio
async def test_crossref_drops_malformed_optional_bibliographic_fields() -> None:
    message = {
        "DOI": "10.1000/xyz",
        "title": ["A study"],
        "type": "journal-article",
        "container-title": [42],
        "volume": 12,
        "issue": "x" * 81,
        "page": " ",
        "article-number": "x\x00y",
    }
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"message": message}))
    async with httpx.AsyncClient(transport=transport) as client:
        result = await CrossrefCitationAdapter(client).lookup("10.1000/xyz")
    assert result is not None
    assert result.journal is None
    assert result.volume is None
    assert result.issue is None
    assert result.pages is None
    assert result.article_number is None
