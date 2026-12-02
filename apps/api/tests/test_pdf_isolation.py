"""PDF parsing runs in a killable, memory-capped, concurrency-limited child process."""

import multiprocessing
import os
import time
from multiprocessing.connection import Connection

import pytest
from fastapi.testclient import TestClient

from evidenceos.infrastructure.config import Settings
from evidenceos.infrastructure.providers.isolated_pdf import (
    IsolatedPdfExtractor,
    PdfParserBusy,
    PdfParseResourceLimit,
    PdfParseTimeout,
    _limit_memory,
)
from evidenceos.infrastructure.providers.pypdf_document import (
    MAX_PDF_BYTES,
    InvalidPdfDocument,
    PdfTooLarge,
    PypdfTextExtractor,
)
from evidenceos.presentation.api.app import create_app
from tests.test_document import sample_pdf

# Workers must be module-level so the child process can import them.


def hanging_worker(conn: Connection, data: bytes, filename: str, memory: int) -> None:
    time.sleep(60)


def crashing_worker(conn: Connection, data: bytes, filename: str, memory: int) -> None:
    os._exit(9)


def memory_bomb_worker(conn: Connection, data: bytes, filename: str, memory: int) -> None:
    try:
        _limit_memory(memory)
        hoard = bytearray(4 * 1024 * 1024 * 1024)
        conn.send(("ok", len(hoard)))
    except MemoryError:
        conn.send(("error", "resources", "PDF exceeds the parser memory limit"))


def extractor(**overrides: object) -> IsolatedPdfExtractor:
    options: dict[str, object] = {"timeout_seconds": 5.0, "max_concurrency": 2, "memory_mb": 512}
    options.update(overrides)
    return IsolatedPdfExtractor(**options)  # type: ignore[arg-type]


def test_child_result_matches_in_process_extraction() -> None:
    raw = sample_pdf("Isolated parsing returns the same page grounded text.")
    assert extractor().extract(raw, "paper.pdf") == PypdfTextExtractor().extract(raw, "paper.pdf")


@pytest.mark.parametrize(
    ("data", "error"),
    [(b"not a pdf", InvalidPdfDocument), (sample_pdf(), InvalidPdfDocument)],
)
def test_child_validation_errors_keep_their_type(data: bytes, error: type[Exception]) -> None:
    with pytest.raises(error):
        extractor().extract(data, "paper.pdf")


def test_oversized_upload_is_rejected_without_starting_a_child() -> None:
    started = time.monotonic()
    with pytest.raises(PdfTooLarge):
        extractor(worker=hanging_worker).extract(b"%PDF-" + b"0" * MAX_PDF_BYTES, "big.pdf")
    assert time.monotonic() - started < 1


def test_hanging_parse_is_killed_at_the_time_limit() -> None:
    started = time.monotonic()
    with pytest.raises(PdfParseTimeout):
        extractor(timeout_seconds=1.0, worker=hanging_worker).extract(b"%PDF-x", "slow.pdf")
    assert time.monotonic() - started < 5
    assert not multiprocessing.active_children(), "timed-out parser process was not killed"


def test_crashed_parser_is_reported_not_raised_raw() -> None:
    with pytest.raises(PdfParseResourceLimit):
        extractor(worker=crashing_worker).extract(b"%PDF-x", "crash.pdf")


@pytest.mark.skipif(os.uname().sysname != "Linux", reason="RLIMIT_AS is Linux-only")
def test_memory_limit_applies_inside_the_child() -> None:
    with pytest.raises(PdfParseResourceLimit, match="memory"):
        extractor(memory_mb=256, worker=memory_bomb_worker).extract(b"%PDF-x", "bomb.pdf")


def test_parser_slots_are_bounded_and_released() -> None:
    limited = extractor(timeout_seconds=1.0, max_concurrency=1)
    assert limited._slots.acquire(timeout=0)  # another request holds the only slot
    with pytest.raises(PdfParserBusy):
        limited.extract(sample_pdf("Busy parser."), "busy.pdf")
    limited._slots.release()
    assert limited.extract(sample_pdf("Slot free again."), "ok.pdf").page_count == 1
    with pytest.raises(PdfParseTimeout):
        extractor(timeout_seconds=1.0, max_concurrency=1, worker=hanging_worker).extract(
            b"%PDF-x", "slow.pdf"
        )
    # Failures release the slot too.
    assert limited._slots.acquire(timeout=0)
    limited._slots.release()


@pytest.mark.parametrize(
    "value",
    [
        {"pdf_parse_timeout_seconds": 0.5},
        {"pdf_parse_max_concurrency": 0},
        {"pdf_parse_memory_mb": 64},
    ],
)
def test_limits_are_validated(value: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        Settings.model_validate(
            {"app_env": "test", "database_url": "postgresql+asyncpg://u:p@h/t", **value}
        )


def test_http_maps_timeout_to_422_and_busy_to_503() -> None:
    app = create_app(Settings(app_env="test", database_url="postgresql+asyncpg://u:p@h/t"))
    app.state.pdf_extractor = extractor(timeout_seconds=1.0, worker=hanging_worker)
    request = {
        "files": {"file": ("paper.pdf", sample_pdf("Some text."), "application/pdf")},
        "data": {"claim": "Chatbot use affects adolescent emotional wellbeing"},
    }
    with TestClient(app) as client:
        slow = client.post("/api/v1/documents/retrieve-passages", **request)
        assert slow.status_code == 422
        assert slow.json() == {"detail": "PDF could not be processed within the time limit"}

        busy_extractor = extractor(timeout_seconds=1.0, max_concurrency=1)
        busy_extractor._slots.acquire()
        app.state.pdf_extractor = busy_extractor
        busy = client.post("/api/v1/documents/retrieve-passages", **request)
        assert busy.status_code == 503
        assert busy.headers["retry-after"] == "5"


def test_failure_to_start_a_child_surfaces_the_real_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limited = extractor(max_concurrency=1)

    def refuse(self: object) -> None:
        raise OSError("cannot fork")

    monkeypatch.setattr(multiprocessing.process.BaseProcess, "start", refuse)
    with pytest.raises(OSError, match="cannot fork"):
        limited.extract(sample_pdf("Never parsed."), "paper.pdf")
    assert limited._slots.acquire(timeout=0), "slot must be released after a start failure"
