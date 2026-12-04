"""Deterministic adversarial OpenAlex acceptance without external requests."""

import asyncio
import json
from collections.abc import AsyncIterator

import httpx
import pytest

from evidenceos.domain.errors import AcademicProviderError
from evidenceos.infrastructure.providers.openalex import OpenAlexSearchAdapter


class SearchStream(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes], *, delay: float = 0) -> None:
        self.chunks = chunks
        self.delay = delay
        self.closed = False
        self.reads = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self.chunks:
            if self.delay:
                await asyncio.sleep(self.delay)
            self.reads += 1
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


def work() -> dict[str, object]:
    return {
        "id": "https://openalex.org/W123",
        "title": "Example study",
        "publication_year": 2025,
    }


@pytest.mark.asyncio
async def test_streamed_search_preserves_metadata_and_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = json.dumps({"results": [work()]}).encode()
    monkeypatch.setattr(OpenAlexSearchAdapter, "MAX_RESPONSE_BYTES", len(body))
    stream = SearchStream([body[:12], body[12:]])

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["api_key"] == "fixture-key"
        assert request.url.params["search"] == "adolescent health"
        assert request.url.params["per_page"] == "2"
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, stream=stream)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        results = await OpenAlexSearchAdapter(client, "fixture-key").search(
            "adolescent health", 2
        )
    assert len(results) == 1
    assert results[0].title == "Example study"
    assert results[0].source_url == "https://openalex.org/W123"
    assert stream.closed


@pytest.mark.asyncio
async def test_stream_budget_rejects_false_content_length(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(OpenAlexSearchAdapter, "MAX_RESPONSE_BYTES", 64)
    stream = SearchStream([b"x" * 40, b"y" * 40, b"never read"])
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, headers={"Content-Length": "1"}, stream=stream)
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(AcademicProviderError):
            await OpenAlexSearchAdapter(client, "fixture-key").search("query", 2)
    assert stream.reads == 2
    assert stream.closed


@pytest.mark.asyncio
async def test_search_deadline_closes_stream() -> None:
    stream = SearchStream([b'{"results":[]}'], delay=1)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=stream))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(AcademicProviderError):
            await OpenAlexSearchAdapter(client, "fixture-key", deadline_seconds=0.01).search(
                "query", 2
            )
    assert stream.reads == 0
    assert stream.closed


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [302, 404, 429, 503])
async def test_provider_errors_are_not_empty_results_or_redirects(status: int) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status, headers={"Location": "https://example.invalid/"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=True
    ) as client:
        with pytest.raises(AcademicProviderError, match="temporarily unavailable") as caught:
            await OpenAlexSearchAdapter(client, "fixture-key").search("query", 2)
    assert calls == 1
    assert caught.value.__suppress_context__
    assert "fixture-key" not in str(caught.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        None,
        {"results": {}},
        {"results": [work(), work(), work()]},
        {"results": [{**work(), "title": "x" * 4001}]},
        {"results": [{**work(), "authorships": [{}] * 1001}]},
    ],
)
async def test_invalid_or_excessive_search_payload(payload: object) -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, content=json.dumps(payload).encode())
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(AcademicProviderError):
            await OpenAlexSearchAdapter(client, "fixture-key").search("query", 2)


@pytest.mark.asyncio
async def test_empty_results_remain_valid() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"results": []}))
    async with httpx.AsyncClient(transport=transport) as client:
        assert await OpenAlexSearchAdapter(client, "fixture-key").search("query", 2) == ()


@pytest.mark.parametrize(
    "source_id",
    ["https://example.invalid/W1", "javascript:alert(1)", "https://openalex.org/W1?x=1"],
)
def test_noncanonical_source_is_not_exposed(source_id: str) -> None:
    assert OpenAlexSearchAdapter._parse_work({**work(), "id": source_id}) is None


@pytest.mark.parametrize("year", [0, 10000, True, "2025"])
def test_invalid_publication_year_is_not_invented(year: object) -> None:
    result = OpenAlexSearchAdapter._parse_work({**work(), "publication_year": year})
    assert result is not None
    assert result.publication_year is None
