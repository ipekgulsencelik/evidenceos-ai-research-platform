"""Bound complete ASGI responses before committing headers to the client.

Current API routes return finite JSON or empty responses. This is an egress
guard, not a limit on allocations performed by upstream serializers.
"""

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_HTTP_RESPONSE_BYTES = 16 * 1024 * 1024
_MAX_RESPONSE_FRAMES = 65536


class _ResponseRejected(Exception):
    """Internal control flow: stop producing a response that cannot be sent."""


class ResponseBodyGuard:
    def __init__(
        self, app: ASGIApp, *, max_bytes: int = MAX_HTTP_RESPONSE_BYTES
    ) -> None:
        if type(max_bytes) is not int or not 1 <= max_bytes <= MAX_HTTP_RESPONSE_BYTES:
            raise ValueError("Invalid HTTP response ceiling")
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start: Message | None = None
        declared: int | None = None
        chunks: list[bytes] = []
        actual = 0
        frames = 0
        committed = False

        async def bounded_send(message: Message) -> None:
            nonlocal start, declared, actual, frames, committed
            if committed:
                raise RuntimeError("Unexpected frame after complete response")
            if message["type"] == "http.response.start":
                if start is not None or message.get("trailers", False):
                    raise _ResponseRejected
                lengths = [
                    value
                    for name, value in message.get("headers", [])
                    if name.lower() == b"content-length"
                ]
                if len(lengths) > 1:
                    raise _ResponseRejected
                if lengths:
                    token = lengths[0]
                    if not token or len(token) > 12 or not token.isdigit():
                        raise _ResponseRejected
                    declared = int(token)
                    if declared > self.max_bytes:
                        raise _ResponseRejected
                start = message
                return
            if message["type"] != "http.response.body" or start is None:
                raise _ResponseRejected
            body = message.get("body", b"")
            more = message.get("more_body", False)
            if not isinstance(body, bytes) or type(more) is not bool:
                raise _ResponseRejected
            frames += 1
            actual += len(body)
            if actual > self.max_bytes or frames > _MAX_RESPONSE_FRAMES:
                raise _ResponseRejected
            if declared is not None and actual > declared:
                raise _ResponseRejected
            if body:
                chunks.append(body)
            if more:
                return
            status = start["status"]
            if status in (204, 304) and actual:
                raise _ResponseRejected
            if (
                declared is not None
                and actual != declared
                and scope.get("method") != "HEAD"
                and status != 304
            ):
                raise _ResponseRejected
            # Only complete, acceptable bodies can reach the actual client.
            committed = True
            await send(start)
            for index, chunk in enumerate(chunks):
                await send(
                    {
                        "type": "http.response.body",
                        "body": chunk,
                        "more_body": index < len(chunks) - 1,
                    }
                )
            if not chunks:
                await send({"type": "http.response.body", "body": b""})

        try:
            await self.app(scope, receive, bounded_send)
            if not committed:
                raise _ResponseRejected
        except _ResponseRejected:
            if committed:
                raise
            chunks.clear()
            response = JSONResponse(
                status_code=500,
                content={"detail": "Response exceeds service limits or is invalid."},
                headers={"Cache-Control": "no-store"},
            )
            await response(scope, receive, send)
