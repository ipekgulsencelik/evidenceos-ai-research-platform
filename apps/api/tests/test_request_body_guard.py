"""Pure ASGI framing and FastAPI defense-in-depth body size tests."""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from evidenceos.infrastructure.config import Settings
from evidenceos.presentation.api.app import create_app
from evidenceos.presentation.api.body_guard import MAX_HTTP_BODY_BYTES, RequestBodyGuard

DATABASE = "postgresql+asyncpg://u:p@localhost:5432/test"


async def exchange(
    *,
    chunks: Sequence[bytes] = (b"",),
    headers: Sequence[tuple[bytes, bytes]] = (),
    max_bytes: int = 16,
    disconnect: bool = False,
    extra_message: Message | None = None,
) -> tuple[int | None, bytes, bool, int]:
    """Send discrete ASGI frames without a network socket or credentials."""
    recorded: list[Message] = []
    received: list[bytes] = []
    called = False
    pulled = 0

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        nonlocal called
        called = True
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            received.append(event.get("body", b""))
            if not event.get("more_body", False):
                break
        await send(
            {
                "type": "http.response.start",
                "status": 204,
                "headers": [],
            }
        )
        await send({"type": "http.response.body", "body": b"".join(received), "more_body": False})

    events: list[Message] = []
    if disconnect:
        events.append({"type": "http.disconnect"})
    else:
        for i, chunk in enumerate(chunks):
            events.append(
                {
                    "type": "http.request",
                    "body": chunk,
                    "more_body": i < len(chunks) - 1,
                }
            )
        if extra_message is not None:
            events.insert(0, extra_message)

    async def receive() -> Message:
        nonlocal pulled
        pulled += 1
        if events:
            return events.pop(0)
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        recorded.append(message)

    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/projects",
        "raw_path": b"/api/v1/projects",
        "headers": list(headers),
        "query_string": b"",
        "http_version": "1.1",
        "scheme": "http",
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 1),
        "root_path": "",
        "asgi": {"version": "3.0"},
    }
    await RequestBodyGuard(app, max_bytes=max_bytes)(scope, receive, send)
    statuses = [msg["status"] for msg in recorded if msg["type"] == "http.response.start"]
    body = b"".join(msg.get("body", b"") for msg in recorded if msg["type"] == "http.response.body")
    return (statuses[0] if statuses else None, body, called, pulled)


@pytest.mark.asyncio
async def test_exact_budget_replayed_without_mutating_content() -> None:
    status, response, called, _ = await exchange(
        chunks=(b"abcd", b"ef", b"1234567890"),
        max_bytes=16,
        headers=[(b"content-length", b"16")],
    )
    assert (status, response, called) == (204, b"abcdef1234567890", True)


@pytest.mark.asyncio
async def test_small_chunked_no_content_length_is_accepted() -> None:
    status, _, called, _ = await exchange(
        chunks=(b"{", b'"ok":true', b"}"),
        max_bytes=20,
        headers=[(b"transfer-encoding", b"chunked")],
    )
    assert (status, called) == (204, True)


@pytest.mark.asyncio
async def test_advertised_oversize_rejected_before_reading_or_authentication() -> None:
    status, response, called, pulled = await exchange(
        chunks=(b"do-not-read",),
        max_bytes=8,
        headers=[(b"content-length", b"900000000")],
    )
    assert (status, called, pulled) == (413, False, 0)
    assert b"do-not-read" not in response


@pytest.mark.asyncio
async def test_actual_stream_over_limit_fails_without_content_length() -> None:
    status, response, called, _ = await exchange(
        chunks=(b"12345678", b"9"),
        max_bytes=8,
    )
    assert (status, called) == (413, False)
    assert b"12345678" not in response


@pytest.mark.asyncio
async def test_underreported_and_overreported_lengths_are_rejected() -> None:
    for expected in (b"1", b"10"):
        status, _, called, _ = await exchange(
            chunks=(b"1234",),
            max_bytes=16,
            headers=[(b"content-length", expected)],
        )
        assert (status, called) == (400, False)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [b"-1", b"+1", b"1 0", b"1, 2", b"001x", b"", b"1\xff"])
async def test_invalid_content_length_rejected(bad: bytes) -> None:
    status, _, called, _ = await exchange(
        chunks=(b"1",),
        headers=[(b"content-length", bad)],
    )
    assert (status, called) == (400, False)


@pytest.mark.asyncio
async def test_duplicate_content_length_even_equal_is_rejected() -> None:
    status, _, called, _ = await exchange(
        chunks=(b"abc",),
        headers=[(b"content-length", b"3"), (b"Content-Length", b"3")],
    )
    assert (status, called) == (400, False)


@pytest.mark.asyncio
async def test_transfer_and_content_length_conflict_is_rejected() -> None:
    status, _, called, _ = await exchange(
        chunks=(b"abc",),
        headers=[(b"content-length", b"3"), (b"transfer-encoding", b"chunked")],
    )
    assert (status, called) == (400, False)


@pytest.mark.asyncio
@pytest.mark.parametrize("encoding", [b"gzip", b"br", b"deflate"])
async def test_unexpected_content_encoding_rejected(encoding: bytes) -> None:
    status, _, called, _ = await exchange(
        chunks=(b"compressed",),
        headers=[(b"content-encoding", encoding)],
    )
    assert (status, called) == (400, False)


@pytest.mark.asyncio
async def test_client_disconnect_is_not_forwarded_to_routes() -> None:
    status, body, called, _ = await exchange(disconnect=True)
    assert (status, body, called) == (None, b"", False)


@pytest.mark.asyncio
async def test_empty_body_passes_with_zero_content_length() -> None:
    status, _, called, _ = await exchange(
        chunks=(b"",),
        headers=[(b"content-length", b"0")],
    )
    assert (status, called) == (204, True)


def test_production_http_entry_rejects_large_body_before_authentication() -> None:
    app = create_app(
        Settings(
            app_env="test",
            database_url=DATABASE,
            security_mode="service_token",
            api_service_token="isolated-security-token-0123456789abcdef",
        )
    )
    response = TestClient(app).post(
        "/api/v1/projects",
        content=b"x" * (MAX_HTTP_BODY_BYTES + 1),
    )
    assert response.status_code == 413
    assert response.json() == {"detail": "Request body too large"}
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-request-id"]


def test_existing_fastapi_application_still_handles_small_health_requests() -> None:
    app = create_app(Settings(database_url=DATABASE, app_env="test", security_mode="local"))
    response = TestClient(app).get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.headers["x-request-id"]


def test_invalid_middleware_ceiling_fails_closed() -> None:
    async def dummy(scope: Scope, receive: Receive, send: Send) -> None:
        del scope, receive, send

    for value in (0, -1, True, MAX_HTTP_BODY_BYTES + 1):
        with pytest.raises(ValueError):
            RequestBodyGuard(dummy, max_bytes=value)
