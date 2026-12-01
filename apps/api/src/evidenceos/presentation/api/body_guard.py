"""Fail-closed, bounded ASGI HTTP request-body gate.

Buffers request content before parsing/authentication; spills to a secure
temporary file after 256 KiB rather than holding large uploads in RAM.
This is a defense-in-depth limit, NOT a replacement for upstream timeouts,
per-IP quotas, ingress byte limits or distributed denial-of-service controls.
No body, URL, credential, content-type or client-supplied identifier is logged.
"""

from __future__ import annotations

from tempfile import SpooledTemporaryFile

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_HTTP_BODY_BYTES = 10 * 1024 * 1024
_MAX_BODY_FRAMES = 65536
_REPLAY_CHUNK = 64 * 1024
_SPOOL_THRESHOLD = 256 * 1024


class RequestBodyGuard:
    """ASGI outer gate for HTTP, including health and anonymous endpoints.

    It validates advertised framing and verifies the *actual* received
    byte count, even when Content-Length is absent or understated. A
    complete acceptable body is replayed to downstream ASGI unmodified.
    """

    def __init__(self, app: ASGIApp, *, max_bytes: int = MAX_HTTP_BODY_BYTES) -> None:
        if type(max_bytes) is not int or not 1 <= max_bytes <= MAX_HTTP_BODY_BYTES:
            raise ValueError("Invalid HTTP body ceiling")
        self.app = app
        self.max_bytes = max_bytes

    @staticmethod
    async def _deny(scope: Scope, receive: Receive, send: Send, status: int) -> None:
        detail = "Request body too large" if status == 413 else "Malformed request framing"
        response = JSONResponse(
            status_code=status,
            content={"detail": detail},
            headers={"Cache-Control": "no-store"},
        )
        await response(scope, receive, send)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        length_values: list[bytes] = []
        encoding_values: list[bytes] = []
        transfer_values: list[bytes] = []
        for name, value in scope.get("headers", []):
            lower = name.lower()
            if lower == b"content-length":
                length_values.append(value)
            elif lower == b"content-encoding":
                encoding_values.append(value)
            elif lower == b"transfer-encoding":
                transfer_values.append(value)

        if len(length_values) > 1 or len(encoding_values) > 1 or len(transfer_values) > 1:
            await self._deny(scope, receive, send, 400)
            return
        if encoding_values and encoding_values[0].lower() != b"identity":
            await self._deny(scope, receive, send, 400)
            return
        if transfer_values:
            if transfer_values[0].lower() != b"chunked" or length_values:
                await self._deny(scope, receive, send, 400)
                return

        declared: int | None = None
        if length_values:
            token = length_values[0]
            if not token or len(token) > 20 or any(byte < 48 or byte > 57 for byte in token):
                await self._deny(scope, receive, send, 400)
                return
            declared = int(token)
            if declared > self.max_bytes:
                await self._deny(scope, receive, send, 413)
                return

        # Pre-read bounded input before hitting FastAPI's multipart parser.
        # SpooledTemporaryFile uses secure temporary storage after threshold;
        # only synthetic or approved request data should hit this runtime.
        with SpooledTemporaryFile(max_size=_SPOOL_THRESHOLD, mode="w+b") as spool:
            actual = 0
            frame_count = 0
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    # Client went away before completing the upload.
                    return
                if message["type"] != "http.request":
                    await self._deny(scope, receive, send, 400)
                    return
                body = message.get("body", b"")
                more = message.get("more_body", False)
                if not isinstance(body, bytes) or type(more) is not bool:
                    await self._deny(scope, receive, send, 400)
                    return
                actual += len(body)
                frame_count += 1
                if actual > self.max_bytes:
                    await self._deny(scope, receive, send, 413)
                    return
                if frame_count > _MAX_BODY_FRAMES:
                    await self._deny(scope, receive, send, 400)
                    return
                spool.write(body)
                if not more:
                    break

            if declared is not None and actual != declared:
                await self._deny(scope, receive, send, 400)
                return

            spool.seek(0)
            sent_complete = False

            async def replay() -> Message:
                nonlocal sent_complete
                if sent_complete:
                    return await receive()
                chunk = spool.read(_REPLAY_CHUNK)
                final = spool.tell() == actual
                if final:
                    sent_complete = True
                return {"type": "http.request", "body": chunk, "more_body": not final}

            await self.app(scope, replay, send)
