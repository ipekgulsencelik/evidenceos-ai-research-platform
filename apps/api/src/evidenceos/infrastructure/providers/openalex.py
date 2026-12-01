"""OpenAlex metadata search; explicit upstream failures are not empty searches."""

from contextlib import suppress
from typing import Any

import httpx

from evidenceos.domain.entities.academic import AcademicAuthor, AcademicWork, normalize_doi
from evidenceos.domain.errors import AcademicConfigurationError, AcademicProviderError, InvalidDoi


def _optional_text(value: object, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    return cleaned if cleaned and len(cleaned) <= limit else None


def _parse_authors(value: object) -> tuple[AcademicAuthor, ...]:
    if not isinstance(value, list):
        return ()
    authors: list[AcademicAuthor] = []
    for entry in value:
        author = entry.get("author") if isinstance(entry, dict) else None
        if not isinstance(author, dict):
            continue
        name = _optional_text(author.get("display_name"), 500)
        if name is None:
            continue
        authors.append(
            AcademicAuthor(
                display_name=name,
                source_id=_optional_text(author.get("id"), 255),
                orcid=_optional_text(author.get("orcid"), 255),
            )
        )
    return tuple(authors)


class OpenAlexSearchAdapter:
    URL = "https://api.openalex.org/works"

    def __init__(self, client: httpx.AsyncClient, api_key: str | None) -> None:
        self._client = client
        self._api_key = api_key

    async def search(self, query: str, limit: int) -> tuple[AcademicWork, ...]:
        if not self._api_key:
            raise AcademicConfigurationError("OpenAlex API key is not configured")
        try:
            response = await self._client.get(
                self.URL,
                params={"search": query, "per_page": limit, "api_key": self._api_key},
            )
            response.raise_for_status()
            payload: Any = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
                raise ValueError("Unexpected OpenAlex payload")
            return tuple(
                work
                for entry in payload["results"]
                if isinstance(entry, dict) and (work := self._parse_work(entry)) is not None
            )
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise AcademicProviderError("OpenAlex search temporarily unavailable") from exc

    @staticmethod
    def _parse_work(item: dict[str, Any]) -> AcademicWork | None:
        source_id, title = item.get("id"), item.get("display_name") or item.get("title")
        if not isinstance(source_id, str) or not isinstance(title, str) or not title.strip():
            return None
        raw_doi = item.get("doi")
        doi = None
        if isinstance(raw_doi, str):
            with suppress(InvalidDoi):
                doi = normalize_doi(raw_doi)
        author_details = _parse_authors(item.get("authorships"))
        authors = tuple(author.display_name for author in author_details)
        year = item.get("publication_year")
        location = item.get("primary_location")
        source = location.get("source") if isinstance(location, dict) else None
        journal = (
            _optional_text(source.get("display_name"), 500)
            if isinstance(source, dict) and source.get("type") == "journal"
            else None
        )
        raw_biblio = item.get("biblio")
        biblio = raw_biblio if isinstance(raw_biblio, dict) else {}
        return AcademicWork(
            source_id=source_id,
            title=title.strip(),
            doi=doi,
            publication_year=year if isinstance(year, int) and not isinstance(year, bool) else None,
            authors=authors,
            source_url=source_id,
            publication_type=_optional_text(item.get("type"), 80),
            journal=journal,
            volume=_optional_text(biblio.get("volume"), 80),
            issue=_optional_text(biblio.get("issue"), 80),
            first_page=_optional_text(biblio.get("first_page"), 80),
            last_page=_optional_text(biblio.get("last_page"), 80),
            author_details=author_details,
        )
