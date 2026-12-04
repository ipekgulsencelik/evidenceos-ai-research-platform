"""Bound untrusted provider JSON before buffering and decoding.

Identity encoding avoids unbounded decompression inside HTTP client decoders.
The byte limit applies to the actual stream even when length is absent or false.
"""

import asyncio
import json
from collections.abc import Mapping
from typing import Any

import httpx


async def read_bounded_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: Mapping[str, str | int] | None = None,
    headers: dict[str, str] | None = None,
    max_bytes: int,
    deadline_seconds: float,
    allow_not_found: bool = False,
) -> Any:
    """Return decoded JSON; optionally map only HTTP 404 to None."""
    request_headers = {**(headers or {}), "Accept": "application/json"}
    request_headers["Accept-Encoding"] = "identity"
    async with asyncio.timeout(deadline_seconds):
        async with client.stream(
            "GET",
            url,
            params=params,
            headers=request_headers,
            follow_redirects=False,
        ) as response:
            if allow_not_found and response.status_code == 404:
                return None
            response.raise_for_status()
            encoding = response.headers.get("content-encoding", "identity").strip().lower()
            if encoding != "identity":
                raise ValueError("Unsupported provider content encoding")
            length = response.headers.get("content-length")
            if length is not None:
                if not length.isascii() or not length.isdecimal() or len(length) > 12:
                    raise ValueError("Invalid provider content length")
                if int(length) > max_bytes:
                    raise ValueError("Provider response exceeds byte budget")
            body = bytearray()
            # HTTPX mock transports may already have consumed an in-memory body.
            # Real network responses use raw streaming, never implicit decompression.
            if response.is_stream_consumed:
                if len(response.content) > max_bytes:
                    raise ValueError("Provider response exceeds byte budget")
                body.extend(response.content)
            else:
                async for chunk in response.aiter_raw():
                    if len(chunk) > max_bytes - len(body):
                        raise ValueError("Provider response exceeds byte budget")
                    body.extend(chunk)
            payload = json.loads(body)
            if payload is None:
                raise ValueError("Unexpected null provider payload")
            return payload
