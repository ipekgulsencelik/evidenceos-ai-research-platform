"""Run PDF text extraction in a killable, memory-capped child process.

pypdf runs in pure Python and can spend unbounded CPU or memory on hostile
input (deeply nested objects, compression bombs). A thread cannot be stopped
from outside, so ``asyncio.to_thread`` alone bounds nothing: the request may
give up while the parse keeps consuming the API process. Here every parse
runs in a separate process that is killed when the time budget is exceeded,
has an address-space limit, and the number of concurrent parses is capped.
"""

from __future__ import annotations

import multiprocessing
import sys
import threading
from collections.abc import Callable
from multiprocessing.connection import Connection
from typing import Any

from evidenceos.domain.entities.document import ExtractedDocument
from evidenceos.infrastructure.providers.pypdf_document import (
    MAX_PDF_BYTES,
    InvalidPdfDocument,
    PdfTooLarge,
    PypdfTextExtractor,
)


class PdfParseTimeout(InvalidPdfDocument):
    """The PDF could not be processed within the time budget."""


class PdfParseResourceLimit(InvalidPdfDocument):
    """The PDF exhausted the parser's memory budget or crashed the parser."""


class PdfParserBusy(Exception):
    """All parser slots stayed busy; the client should retry later."""


Worker = Callable[[Connection, bytes, str, int], None]


def _limit_memory(memory_bytes: int) -> None:
    if memory_bytes <= 0 or sys.platform != "linux":
        return
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))


def parse_in_child(conn: Connection, data: bytes, filename: str, memory_bytes: int) -> None:
    """Child-process entry point. Sends ("ok", doc) or ("error", kind, message)."""
    try:
        _limit_memory(memory_bytes)
        conn.send(("ok", PypdfTextExtractor().extract(data, filename)))
    except PdfTooLarge as exc:
        conn.send(("error", "too_large", str(exc)))
    except InvalidPdfDocument as exc:
        conn.send(("error", "invalid", str(exc)))
    except MemoryError:
        conn.send(("error", "resources", "PDF exceeds the parser memory limit"))
    except BaseException:  # noqa: BLE001 - never leak parser internals to clients
        conn.send(("error", "invalid", "PDF is damaged or cannot be parsed"))
    finally:
        conn.close()


def _context() -> multiprocessing.context.BaseContext:
    if "forkserver" in multiprocessing.get_all_start_methods():
        # A clean, single-threaded server process forks each child; never fork
        # the multi-threaded API process itself. Preloading pypdf keeps
        # per-request start-up small.
        ctx = multiprocessing.get_context("forkserver")
        ctx.set_forkserver_preload(["evidenceos.infrastructure.providers.pypdf_document"])
        return ctx
    return multiprocessing.get_context("spawn")


class IsolatedPdfExtractor:
    """DocumentTextExtractor that parses each PDF in a bounded child process."""

    def __init__(
        self,
        *,
        timeout_seconds: float,
        max_concurrency: int,
        memory_mb: int,
        worker: Worker = parse_in_child,
    ) -> None:
        if timeout_seconds <= 0 or max_concurrency < 1 or memory_mb < 0:
            raise ValueError("Invalid PDF parser limits")
        self._timeout = timeout_seconds
        self._memory_bytes = memory_mb * 1024 * 1024
        self._slots = threading.BoundedSemaphore(max_concurrency)
        self._worker = worker
        self._ctx = _context()

    def extract(self, data: bytes, filename: str) -> ExtractedDocument:
        # Cheap checks stay in-process; no child is started for oversized input.
        if len(data) > MAX_PDF_BYTES:
            raise PdfTooLarge("PDF exceeds the 8 MiB upload limit")
        if not self._slots.acquire(timeout=self._timeout):
            raise PdfParserBusy("PDF processing is busy; retry shortly")
        try:
            return self._run(data, filename)
        finally:
            self._slots.release()

    def _run(self, data: bytes, filename: str) -> ExtractedDocument:
        receiver, sender = self._ctx.Pipe(duplex=False)
        process: Any = self._ctx.Process(  # type: ignore[attr-defined]
            target=self._worker,
            args=(sender, data, filename, self._memory_bytes),
            daemon=True,
        )
        started = False
        try:
            process.start()
            started = True
            sender.close()
            if not receiver.poll(self._timeout):
                raise PdfParseTimeout("PDF could not be processed within the time limit")
            try:
                message = receiver.recv()
            except EOFError:
                # The child died without answering (e.g. killed by the kernel).
                raise PdfParseResourceLimit("PDF exceeds the parser resource limits") from None
        finally:
            receiver.close()
            if started:
                if process.is_alive():
                    process.kill()
                process.join(timeout=5)
                if not process.is_alive():
                    process.close()
            else:
                sender.close()

        if message[0] == "ok":
            document: ExtractedDocument = message[1]
            return document
        _, kind, text = message
        if kind == "too_large":
            raise PdfTooLarge(text)
        if kind == "resources":
            raise PdfParseResourceLimit(text)
        raise InvalidPdfDocument(text)
