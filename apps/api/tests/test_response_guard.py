"""Exercise the response guard at its ASGI boundary and through FastAPI."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from starlette.responses import Response
from starlette.types import Message, Receive, Scope, Send

from evidenceos.infrastructure.config import Settings
from evidenceos.presentation.api.app import create_app
from evidenceos.presentation.api.response_guard import ResponseBodyGuard

DB = "postgresql+asyncpg://u:p@localhost:5432/test"


def start(headers: list[tuple[bytes, bytes]] | None = None) -> Message:
    return {"type": "http.response.start", "status": 200, "headers": headers or []}


def body(value: bytes, *, more: bool = False) -> Message:
    return {"type": "http.response.body", "body": value, "more_body": more}


async def exercise(messages: list[Message], *, limit: int = 8) -> list[Message]:
    emitted: list[Message] = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        for message in messages:
            await send(message)

    async def receive() -> Message:
        return {"type": "http.request", "body": b""}

    async def send(message: Message) -> None:
        emitted.append(message)

    await ResponseBodyGuard(app, max_bytes=limit)(
        {"type": "http", "method": "GET"}, receive, send
    )
    return emitted


@pytest.mark.asyncio
async def test_exact_boundary_preserves_chunks_and_headers() -> None:
    headers = [(b"content-length", b"8"), (b"x-test", b"retained")]
    messages = [start(headers), body(b"1234", more=True), body(b"5678")]
    assert await exercise(messages) == messages


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "messages",
    [
        [start([(b"content-length", b"9")]), body(b"private")],
        [start(), body(b"private", more=True), body(b"xx")],
        [start([(b"content-length", b"1")]), body(b"private")],
        [start([(b"content-length", b"8")]), body(b"private")],
        [start([(b"content-length", b"-1")]), body(b"private")],
        [start([(b"content-length", b"7"), (b"content-length", b"7")]), body(b"private")],
        [start(), body(b"private", more=True)],
        [body(b"private")],
        [start(), start()],
    ],
)
async def test_rejection_is_atomic_and_never_reflects_original_body(
    messages: list[Message],
) -> None:
    emitted = await exercise(messages)
    assert len(emitted) == 2
    assert emitted[0]["status"] == 500
    assert (b"cache-control", b"no-store") in emitted[0]["headers"]
    assert b"private" not in emitted[1]["body"]


@pytest.mark.asyncio
async def test_empty_frames_count_toward_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("evidenceos.presentation.api.response_guard._MAX_RESPONSE_FRAMES", 2)
    emitted = await exercise([start(), body(b"", more=True), body(b"", more=True), body(b"")])
    assert emitted[0]["status"] == 500


def test_fastapi_response_budget_retains_request_id_and_empty_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Inject a small ceiling without constructing a large response in the test.
    def small_guard(app: object) -> ResponseBodyGuard:
        from typing import cast

        from starlette.types import ASGIApp

        return ResponseBodyGuard(cast(ASGIApp, app), max_bytes=128)

    monkeypatch.setattr("evidenceos.presentation.api.app.ResponseBodyGuard", small_guard)
    app = create_app(Settings(app_env="test", database_url=DB))

    @app.get("/large-response")
    def large_response() -> Response:
        return Response(b"private" * 40)

    @app.delete("/empty-response", status_code=204)
    def empty_response() -> Response:
        return Response(status_code=204)

    client = TestClient(app)
    result = client.get("/large-response", headers={"X-Request-ID": "forged"})
    assert result.status_code == 500
    assert result.headers["cache-control"] == "no-store"
    assert UUID(result.headers["X-Request-ID"])
    assert "private" not in result.text
    empty = client.delete("/empty-response")
    assert empty.status_code == 204
    assert empty.content == b""
