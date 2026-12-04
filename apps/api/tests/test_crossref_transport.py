"""Adversarial upstream responses without real network calls."""

import asyncio
from collections.abc import AsyncIterator

import httpx
import pytest

from evidenceos.domain.errors import AcademicProviderError
from evidenceos.infrastructure.providers.crossref import CrossrefCitationAdapter


class TrackingStream(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes], *, delay: float = 0) -> None:
        self.chunks = chunks
        self.delay = delay
        self.reads = 0
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self.chunks:
            if self.delay:
                await asyncio.sleep(self.delay)
            self.reads += 1
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.asyncio
@pytest.mark.parametrize("declared_length", [None, "1"])
async def test_stream_limit_applies_even_without_truthful_length(
    monkeypatch: pytest.MonkeyPatch, declared_length: str | None
) -> None:
    monkeypatch.setattr(CrossrefCitationAdapter, "MAX_RESPONSE_BYTES", 64)
    stream = TrackingStream([b"x" * 40, b"y" * 40, b"never read"])
    headers = {"Content-Length": declared_length} if declared_length is not None else {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, headers=headers, stream=stream)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(AcademicProviderError, match="temporarily unavailable"):
            await CrossrefCitationAdapter(client).lookup("10.1000/example")
    assert stream.reads == 2
    assert stream.closed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "headers",
    [
        {"Content-Length": "65"},
        {"Content-Length": "-1"},
        {"Content-Length": "1, 2"},
        {"Content-Encoding": "gzip"},
        {"Content-Encoding": "br"},
    ],
)
async def test_invalid_headers_rejected_before_stream_read(
    monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]
) -> None:
    monkeypatch.setattr(CrossrefCitationAdapter, "MAX_RESPONSE_BYTES", 64)
    stream = TrackingStream([b"untrusted"])
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, headers=headers, stream=stream)
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(AcademicProviderError):
            await CrossrefCitationAdapter(client).lookup("10.1000/example")
    assert stream.reads == 0
    assert stream.closed


@pytest.mark.asyncio
async def test_total_deadline_closes_slow_stream() -> None:
    stream = TrackingStream([b'{"message":', b'{"title":["Study"]}}'], delay=1)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=stream))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(AcademicProviderError):
            await CrossrefCitationAdapter(client, deadline_seconds=0.01).lookup(
                "10.1000/example"
            )
    assert stream.closed
    assert stream.reads == 0


@pytest.mark.asyncio
async def test_stream_success_at_exact_byte_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    body = b'{"message":{"title":["Study"],"DOI":"10.1000/example"}}'
    monkeypatch.setattr(CrossrefCitationAdapter, "MAX_RESPONSE_BYTES", len(body))
    stream = TrackingStream([body[:10], body[10:]])
    transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=stream))
    async with httpx.AsyncClient(transport=transport) as client:
        result = await CrossrefCitationAdapter(client).lookup("10.1000/example")
    assert result is not None
    assert result.title == "Study"
    assert stream.closed


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [b"null", b"not JSON", b"[" * 2000 + b"]" * 2000])
async def test_malformed_success_payload_is_not_not_found(body: bytes) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(AcademicProviderError):
            await CrossrefCitationAdapter(client).lookup("10.1000/example")


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [404, 429, 500, 302])
async def test_provider_status_semantics_without_body_or_redirect(status: int) -> None:
    stream = TrackingStream([b"not read"])
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            status, headers={"Location": "https://example.invalid/"}, stream=stream
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=True
    ) as client:
        adapter = CrossrefCitationAdapter(client)
        if status == 404:
            assert await adapter.lookup("10.1000/example") is None
        else:
            with pytest.raises(AcademicProviderError):
                await adapter.lookup("10.1000/example")
    assert calls == 1
    assert stream.reads == 0
    assert stream.closed
