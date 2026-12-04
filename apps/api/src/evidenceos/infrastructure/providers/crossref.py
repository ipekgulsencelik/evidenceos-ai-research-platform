"""Crossref DOI metadata lookup; never interprets absence as a nonexistent DOI globally."""

from urllib.parse import quote

import httpx

from evidenceos.domain.entities.academic import CitationAuthor, CitationMetadata, normalize_doi
from evidenceos.domain.errors import AcademicProviderDataError, AcademicProviderError
from evidenceos.infrastructure.providers.bounded_json import (
    is_provider_health_failure,
    read_bounded_json,
)


def _text(value: object, maximum: int = 500) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    if not cleaned or len(cleaned) > maximum or any(ord(c) < 32 for c in cleaned):
        return None
    return cleaned


def _container_title(value: object) -> str | None:
    if not isinstance(value, list) or not value:
        return None
    return _text(value[0])


def _parse_authors(value: object) -> tuple[CitationAuthor, ...]:
    # Do not silently drop an author and produce an incomplete ordered byline.
    if not isinstance(value, list) or len(value) > 1000:
        return ()
    authors: list[CitationAuthor] = []
    for item in value:
        if not isinstance(item, dict):
            return ()
        given = _text(item.get("given"))
        family = _text(item.get("family"))
        literal = _text(item.get("name"))
        if literal:
            if given or family:
                return ()
        elif not family:
            return ()
        authors.append(
            CitationAuthor(
                given_name=given,
                family_name=family,
                literal_name=literal,
                orcid=_text(item.get("ORCID")),
            )
        )
    return tuple(authors)


class CrossrefCitationAdapter:
    BASE_URL = "https://api.crossref.org/works/"
    MAX_RESPONSE_BYTES = 2 * 1024 * 1024

    def __init__(
        self,
        client: httpx.AsyncClient,
        contact_email: str | None = None,
        *,
        deadline_seconds: float = 8.0,
    ) -> None:
        self._client = client
        self._contact_email = contact_email
        self._deadline_seconds = deadline_seconds

    async def lookup(self, doi: str) -> CitationMetadata | None:
        params = {"mailto": self._contact_email} if self._contact_email else None
        headers = {
            "User-Agent": (
                "EvidenceOS/0.2 "
                "(+https://github.com/ipekgulsencelik/evidenceos-ai-research-platform)"
            )
        }
        try:
            payload = await read_bounded_json(
                self._client,
                self.BASE_URL + quote(doi, safe=""),
                params=params,
                headers=headers,
                max_bytes=self.MAX_RESPONSE_BYTES,
                deadline_seconds=self._deadline_seconds,
                allow_not_found=True,
            )
            if payload is None:
                return None
            if not isinstance(payload, dict) or not isinstance(payload.get("message"), dict):
                raise ValueError("Unexpected Crossref payload")
            item = payload["message"]
            titles = item.get("title")
            if not isinstance(titles, list) or not titles or not isinstance(titles[0], str):
                raise ValueError("Crossref title missing")
            year = None
            published = item.get("published") or item.get("issued")
            if isinstance(published, dict):
                parts = published.get("date-parts")
                if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0]:
                    value = parts[0][0]
                    if isinstance(value, int) and not isinstance(value, bool):
                        year = value
            reported_doi = item.get("DOI")
            authors: tuple[CitationAuthor, ...] = ()
            if reported_doi is not None:
                if not isinstance(reported_doi, str) or normalize_doi(reported_doi) != doi:
                    raise ValueError("Crossref DOI mismatch")
                authors = _parse_authors(item.get("author"))
            return CitationMetadata(
                doi=doi,
                title=titles[0].strip(),
                publication_year=year,
                source_url=f"https://doi.org/{doi}",
                authors=authors,
                publication_type=_text(item.get("type"), 80) if reported_doi else None,
                journal=(
                    _container_title(item.get("container-title"))
                    if reported_doi and item.get("type") == "journal-article"
                    else None
                ),
                volume=_text(item.get("volume"), 80) if reported_doi else None,
                issue=_text(item.get("issue"), 80) if reported_doi else None,
                pages=_text(item.get("page"), 160) if reported_doi else None,
                article_number=_text(item.get("article-number"), 80) if reported_doi else None,
            )
        except (
            httpx.HTTPError,
            ValueError,
            TypeError,
            KeyError,
            TimeoutError,
            RecursionError,
        ) as exc:
            # Only provider-health failures may count towards the shared circuit.
            error = (
                AcademicProviderError
                if is_provider_health_failure(exc)
                else AcademicProviderDataError
            )
            raise error("Crossref lookup temporarily unavailable") from exc
