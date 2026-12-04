"""Only provider-health failures may trip the shared academic circuit.

A well-framed provider answer that is unusable for one request (an alias DOI
redirect, HTTP 400/404/410/422, a mismatched record, one oversized record)
is an AcademicProviderDataError. It still reaches the client as HTTP 502, but
must never let one user's input isolate the provider for everyone.
"""

import json
from collections.abc import Callable

import httpx
import pytest

from evidenceos.domain.errors import (
    AcademicProviderCircuitOpen,
    AcademicProviderDataError,
    AcademicProviderError,
)
from evidenceos.infrastructure.providers.bounded_json import is_provider_health_failure
from evidenceos.infrastructure.providers.bulkhead import ProviderBulkhead
from evidenceos.infrastructure.providers.circuit_breaker import CircuitBreaker
from evidenceos.infrastructure.providers.crossref import CrossrefCitationAdapter
from evidenceos.infrastructure.providers.openalex import OpenAlexSearchAdapter
from evidenceos.infrastructure.providers.resilient_academic import ResilientCitationLookup

DOI = "10.1234/example"


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def status_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://provider.test/x")
    return httpx.HTTPStatusError("x", request=request, response=httpx.Response(status))


@pytest.mark.parametrize("status", [500, 502, 503, 504, 429, 408, 401, 403])
def test_unavailability_and_credential_statuses_are_health_failures(status: int) -> None:
    assert is_provider_health_failure(status_error(status))


@pytest.mark.parametrize("status", [301, 302, 400, 404, 410, 414, 422])
def test_request_specific_statuses_are_not_health_failures(status: int) -> None:
    assert not is_provider_health_failure(status_error(status))


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("down"),
        httpx.ConnectTimeout("slow"),
        httpx.ReadTimeout("slow"),
        TimeoutError(),
    ],
)
def test_no_timely_response_is_a_health_failure(error: BaseException) -> None:
    assert is_provider_health_failure(error)


@pytest.mark.parametrize("error", [ValueError("bad record"), TypeError(), KeyError("x")])
def test_record_problems_are_not_health_failures(error: BaseException) -> None:
    assert not is_provider_health_failure(error)


def crossref_record(reported_doi: str) -> httpx.Response:
    body = {"message": {"DOI": reported_doi, "title": ["A title"], "type": "journal-article"}}
    return httpx.Response(200, content=json.dumps(body).encode())


def crossref_client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def raise_connect_error(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("down", request=request)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handler", "data_error"),
    [
        (lambda request: crossref_record("10.9999/canonical"), True),
        (lambda request: httpx.Response(301, headers={"Location": "https://x/"}), True),
        (lambda request: httpx.Response(400), True),
        (lambda request: httpx.Response(410), True),
        (lambda request: httpx.Response(200, content=b'{"message": {"title": []}}'), True),
        (lambda request: httpx.Response(503), False),
        (lambda request: httpx.Response(429), False),
        (raise_connect_error, False),
    ],
)
async def test_crossref_classifies_data_and_health_failures(
    handler: Callable[[httpx.Request], httpx.Response], data_error: bool
) -> None:
    async with crossref_client(handler) as client:
        with pytest.raises(AcademicProviderError, match="temporarily unavailable") as caught:
            await CrossrefCitationAdapter(client).lookup(DOI)
    assert isinstance(caught.value, AcademicProviderDataError) is data_error


@pytest.mark.asyncio
async def test_crossref_oversized_record_is_a_data_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(CrossrefCitationAdapter, "MAX_RESPONSE_BYTES", 64)
    async with crossref_client(lambda request: httpx.Response(200, content=b"x" * 200)) as client:
        with pytest.raises(AcademicProviderDataError):
            await CrossrefCitationAdapter(client).lookup(DOI)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response", "data_error"),
    [
        (httpx.Response(400), True),
        (httpx.Response(200, content=json.dumps({"results": [{}] * 26}).encode()), True),
        (httpx.Response(500), False),
        (httpx.Response(403), False),
    ],
)
async def test_openalex_classifies_and_never_leaks_the_key(
    response: httpx.Response, data_error: bool
) -> None:
    key = "secret-openalex-key-for-test"
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: response)) as c:
        with pytest.raises(AcademicProviderError) as caught:
            await OpenAlexSearchAdapter(c, key).search("query", 25)
    assert isinstance(caught.value, AcademicProviderDataError) is data_error
    assert caught.value.__cause__ is None
    assert key not in str(caught.value)


async def data_error() -> int:
    raise AcademicProviderDataError("unusable record")


async def health_error() -> int:
    raise AcademicProviderError("provider down")


async def success() -> int:
    return 42


@pytest.mark.asyncio
async def test_data_errors_never_trip_and_reset_the_consecutive_count() -> None:
    breaker = CircuitBreaker(failure_threshold=3, cooldown_seconds=10, clock=Clock())
    for _ in range(10):
        with pytest.raises(AcademicProviderDataError):
            await breaker.execute(data_error)
    assert await breaker.execute(success) == 42
    # health, health, data (provider answered), health, health: never 3 in a row.
    for operation in (health_error, health_error, data_error, health_error, health_error):
        with pytest.raises(AcademicProviderError):
            await breaker.execute(operation)
    assert await breaker.execute(success) == 42
    for _ in range(3):
        with pytest.raises(AcademicProviderError):
            await breaker.execute(health_error)
    with pytest.raises(AcademicProviderCircuitOpen):
        await breaker.execute(success)


@pytest.mark.asyncio
async def test_data_error_from_a_half_open_probe_closes_the_circuit() -> None:
    clock = Clock()
    breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=10, clock=clock)
    with pytest.raises(AcademicProviderError):
        await breaker.execute(health_error)
    clock.now = 10
    with pytest.raises(AcademicProviderDataError):
        await breaker.execute(data_error)  # the probe: provider answered
    assert await breaker.execute(success) == 42  # closed, not stranded or reopened


@pytest.mark.asyncio
async def test_one_users_unusable_doi_cannot_isolate_crossref_for_others() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        doi = httpx.URL("http://x/" + request.url.path.split("/works/", 1)[1]).path[1:]
        return crossref_record("10.9999/canonical" if doi == "10.1234/alias" else doi)

    async with crossref_client(handler) as client:
        lookup = ResilientCitationLookup(
            CrossrefCitationAdapter(client), CircuitBreaker(), ProviderBulkhead(max_in_flight=4)
        )
        for _ in range(5):
            with pytest.raises(AcademicProviderDataError):
                await lookup.lookup("10.1234/alias")
        record = await lookup.lookup(DOI)
    assert record is not None and record.doi == DOI


@pytest.mark.asyncio
async def test_a_genuinely_failing_provider_still_opens_the_circuit() -> None:
    async with crossref_client(lambda request: httpx.Response(503)) as client:
        lookup = ResilientCitationLookup(
            CrossrefCitationAdapter(client), CircuitBreaker(), ProviderBulkhead(max_in_flight=4)
        )
        for _ in range(3):
            with pytest.raises(AcademicProviderError):
                await lookup.lookup(DOI)
        with pytest.raises(AcademicProviderCircuitOpen):
            await lookup.lookup(DOI)
