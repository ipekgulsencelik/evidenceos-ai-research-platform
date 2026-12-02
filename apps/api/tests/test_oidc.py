"""No-network OIDC access token verification and RBAC integration regression tests."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm
from pydantic import ValidationError

from evidenceos.domain.entities.access import stable_subject_key
from evidenceos.domain.entities.project import ResearchProject
from evidenceos.infrastructure.config import Settings
from evidenceos.infrastructure.oidc import (
    InvalidOidcToken,
    OidcAccessTokenVerifier,
    OidcProviderUnavailable,
)
from evidenceos.presentation.api.app import create_app
from evidenceos.presentation.api.dependencies import get_uow_factory
from tests.fakes import FakeAccessAuditRepository, FakeMembershipRepository, FakeUnitOfWork

ISSUER = "https://idp.example/tenant"
AUDIENCE = "evidenceos-api"
JWKS_URL = "https://idp.example/tenant/jwks"
DATABASE = "postgresql+asyncpg://u:p@localhost:5432/test"


@pytest.fixture(scope="module")
def private_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def jwks(private_key: rsa.RSAPrivateKey) -> dict[str, Any]:
    key = json.loads(RSAAlgorithm.to_jwk(private_key.public_key()))
    key.update({"kid": "primary", "use": "sig", "alg": "RS256"})
    return {"keys": [key]}


def oidc_settings(**overrides: str) -> Settings:
    values: dict[str, str] = {
        "app_env": "test",
        "database_url": DATABASE,
        "security_mode": "oidc",
        "oidc_issuer": ISSUER,
        "oidc_audience": AUDIENCE,
        "oidc_jwks_url": JWKS_URL,
    }
    values.update(overrides)
    return Settings.model_validate(values)


def signed_token(
    key: rsa.RSAPrivateKey,
    changes: dict[str, Any] | None = None,
    *,
    kid: str = "primary",
) -> str:
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "researcher-123",
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=5),
    }
    claims.update(changes or {})
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


def mock_client(
    jwks: dict[str, Any],
    *,
    status: int = 200,
    calls: list[str] | None = None,
) -> httpx.AsyncClient:
    def handle(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(str(request.url))
        assert str(request.url) == JWKS_URL
        return httpx.Response(status, stream=httpx.ByteStream(json.dumps(jwks).encode("utf-8")))

    return httpx.AsyncClient(transport=httpx.MockTransport(handle))


@pytest.mark.parametrize(
    "changes",
    [
        {"oidc_audience": ""},
        {"oidc_issuer": ""},
        {"oidc_jwks_url": ""},
        {"oidc_issuer": "http://idp.example"},
        {"oidc_jwks_url": "http://idp.example/keys"},
        {"oidc_jwks_url": "https://someone@idp.example/keys"},
        {"oidc_jwks_url": "https://idp.example/keys#attack"},
    ],
)
def test_oidc_configuration_rejects_missing_or_unsafe_trust_anchors(
    changes: dict[str, str],
) -> None:
    with pytest.raises(ValidationError):
        oidc_settings(**changes)


def test_oidc_mode_allows_pinned_production_configuration() -> None:
    config = oidc_settings(
        app_env="production",
        rate_limit_enabled="true",
        rate_limit_redis_url="rediss://redis.test:6379",
        rate_limit_redis_password="separate-test-redis-password-1234567890",
    )
    assert config.security_mode == "oidc"


@pytest.mark.asyncio
async def test_valid_signed_access_token_maps_to_scoped_principal(
    private_key: rsa.RSAPrivateKey,
    jwks: dict[str, Any],
) -> None:
    calls: list[str] = []
    async with mock_client(jwks, calls=calls) as client:
        verifier = OidcAccessTokenVerifier(oidc_settings(), client)
        first = await verifier.verify(signed_token(private_key))
        second = await verifier.verify(signed_token(private_key))
    assert first.kind == "oidc_user"
    assert first.key == stable_subject_key(ISSUER, "researcher-123")
    assert second == first
    assert calls == [JWKS_URL]


@pytest.mark.parametrize(
    "invalid_claims",
    [
        {"iss": "https://another.example"},
        {"aud": "some-other-api"},
        {"sub": ""},
        {"sub": 42},
        {"exp": datetime(2020, 1, 1, tzinfo=UTC)},
        {"nbf": datetime.now(UTC) + timedelta(hours=1)},
        {"iat": datetime.now(UTC) + timedelta(hours=1)},
    ],
)
@pytest.mark.asyncio
async def test_invalid_identity_claims_are_rejected(
    private_key: rsa.RSAPrivateKey,
    jwks: dict[str, Any],
    invalid_claims: dict[str, Any],
) -> None:
    async with mock_client(jwks) as client:
        verifier = OidcAccessTokenVerifier(oidc_settings(), client)
        with pytest.raises(InvalidOidcToken):
            await verifier.verify(signed_token(private_key, invalid_claims))


@pytest.mark.asyncio
async def test_rejects_untrusted_keys_algorithms_and_malformed_tokens(
    private_key: rsa.RSAPrivateKey,
    jwks: dict[str, Any],
) -> None:
    untrusted = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    tokens = [
        signed_token(private_key, kid="unknown"),
        signed_token(untrusted),
        jwt.encode(
            {"iss": ISSUER, "aud": AUDIENCE, "sub": "bad"},
            "not-a-trusted-key",
            algorithm="HS256",
            headers={"kid": "primary"},
        ),
        "not-a-jwt",
        "a" * 8200,
    ]
    async with mock_client(jwks) as client:
        verifier = OidcAccessTokenVerifier(oidc_settings(), client)
        for token in tokens:
            with pytest.raises(InvalidOidcToken):
                await verifier.verify(token)


@pytest.mark.asyncio
async def test_expiry_is_required_even_for_valid_signature(
    private_key: rsa.RSAPrivateKey,
    jwks: dict[str, Any],
) -> None:
    now = datetime.now(UTC)
    missing_exp = jwt.encode(
        {"iss": ISSUER, "aud": AUDIENCE, "sub": "researcher", "iat": now},
        private_key,
        algorithm="RS256",
        headers={"kid": "primary"},
    )
    async with mock_client(jwks) as client:
        with pytest.raises(InvalidOidcToken):
            await OidcAccessTokenVerifier(oidc_settings(), client).verify(missing_exp)


@pytest.mark.parametrize(
    "bad_jwks",
    [
        {"keys": []},
        {"keys": "not-an-array"},
        {"keys": [{"kid": "hmac", "kty": "oct", "k": "fake"}]},
    ],
)
@pytest.mark.asyncio
async def test_unusable_jwks_causes_fail_closed_unavailable(
    private_key: rsa.RSAPrivateKey,
    bad_jwks: dict[str, Any],
) -> None:
    async with mock_client(bad_jwks) as client:
        with pytest.raises(OidcProviderUnavailable):
            await OidcAccessTokenVerifier(oidc_settings(), client).verify(signed_token(private_key))


@pytest.mark.asyncio
async def test_jwks_stream_is_stopped_before_oversized_body_is_downloaded(
    private_key: rsa.RSAPrivateKey,
) -> None:
    """Unbounded or decompressed JWKS bodies must not be buffered in memory."""
    emitted = [0]

    class GiantStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            for _ in range(2000):
                emitted[0] += 1
                yield b"x" * 4096

    def handle(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == JWKS_URL
        return httpx.Response(200, stream=GiantStream())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        verifier = OidcAccessTokenVerifier(oidc_settings(), client)
        with pytest.raises(OidcProviderUnavailable):
            await verifier.verify(signed_token(private_key))
    # 2000 chunks existed, but verifier must stop after about 64 KiB.
    assert emitted[0] <= 20


@pytest.mark.asyncio
async def test_failed_unknown_kid_refresh_uses_cooldown(
    private_key: rsa.RSAPrivateKey,
    jwks: dict[str, Any],
) -> None:
    """Malicious unknown kids cannot hammer a failing IdP on every request."""
    calls: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if len(calls) == 1:
            return httpx.Response(200, stream=httpx.ByteStream(json.dumps(jwks).encode("utf-8")))
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        verifier = OidcAccessTokenVerifier(oidc_settings(), client)
        await verifier.verify(signed_token(private_key))
        forged_unknown_kid = signed_token(private_key, kid="malicious-unknown-kid")
        for _ in range(4):
            with pytest.raises(OidcProviderUnavailable):
                await verifier.verify(forged_unknown_kid)
    assert calls == [JWKS_URL, JWKS_URL]


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def outage_after_first_fetch(
    jwks: dict[str, Any], calls: list[str], *, outage: list[bool]
) -> httpx.AsyncClient:
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if outage[0]:
            return httpx.Response(503)
        return httpx.Response(200, stream=httpx.ByteStream(json.dumps(jwks).encode("utf-8")))

    return httpx.AsyncClient(transport=httpx.MockTransport(handle))


@pytest.mark.asyncio
async def test_expired_cache_keeps_known_keys_during_bounded_jwks_outage(
    private_key: rsa.RSAPrivateKey,
    jwks: dict[str, Any],
) -> None:
    """A short IdP outage must not turn every authenticated request into 503."""
    calls: list[str] = []
    outage = [False]
    clock = FakeClock()
    async with outage_after_first_fetch(jwks, calls, outage=outage) as client:
        verifier = OidcAccessTokenVerifier(
            oidc_settings(oidc_jwks_max_stale_seconds="600"), client, clock=clock
        )
        await verifier.verify(signed_token(private_key))
        outage[0] = True

        clock.now += 301  # cache expired, refresh fails, stale grace applies
        principal = await verifier.verify(signed_token(private_key))
        assert principal.kind == "oidc_user"
        clock.now += 2  # inside the 5 s retry backoff: no new fetch attempt
        await verifier.verify(signed_token(private_key))
        assert len(calls) == 2

        # Unknown key IDs are never trusted from a stale cache.
        with pytest.raises(OidcProviderUnavailable):
            await verifier.verify(signed_token(private_key, kid="rotated-in-during-outage"))

        # Invalid tokens are still rejected as invalid, not waved through.
        with pytest.raises(InvalidOidcToken):
            await verifier.verify(
                signed_token(private_key, {"exp": datetime.now(UTC) - timedelta(minutes=5)})
            )

        clock.now = 1000.0 + 300 + 600  # grace exhausted: fail closed
        with pytest.raises(OidcProviderUnavailable):
            await verifier.verify(signed_token(private_key))

        outage[0] = False
        clock.now += 6  # past the retry backoff; provider recovered
        await verifier.verify(signed_token(private_key))


@pytest.mark.asyncio
async def test_zero_stale_grace_fails_closed_immediately(
    private_key: rsa.RSAPrivateKey,
    jwks: dict[str, Any],
) -> None:
    calls: list[str] = []
    outage = [False]
    clock = FakeClock()
    async with outage_after_first_fetch(jwks, calls, outage=outage) as client:
        verifier = OidcAccessTokenVerifier(
            oidc_settings(oidc_jwks_max_stale_seconds="0"), client, clock=clock
        )
        await verifier.verify(signed_token(private_key))
        outage[0] = True
        clock.now += 301
        with pytest.raises(OidcProviderUnavailable):
            await verifier.verify(signed_token(private_key))


@pytest.mark.asyncio
async def test_first_fetch_failure_has_no_stale_keys_to_fall_back_to(
    private_key: rsa.RSAPrivateKey,
    jwks: dict[str, Any],
) -> None:
    async with outage_after_first_fetch(jwks, [], outage=[True]) as client:
        verifier = OidcAccessTokenVerifier(oidc_settings(), client, clock=FakeClock())
        with pytest.raises(OidcProviderUnavailable):
            await verifier.verify(signed_token(private_key))


@pytest.mark.asyncio
async def test_requests_do_not_queue_behind_a_hanging_refresh_when_stale_keys_exist(
    private_key: rsa.RSAPrivateKey,
    jwks: dict[str, Any],
) -> None:
    release = asyncio.Event()
    refresh_started = asyncio.Event()
    calls: list[str] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if len(calls) > 1:
            refresh_started.set()
            await release.wait()
            return httpx.Response(503)
        return httpx.Response(200, stream=httpx.ByteStream(json.dumps(jwks).encode("utf-8")))

    clock = FakeClock()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        verifier = OidcAccessTokenVerifier(oidc_settings(), client, clock=clock)
        await verifier.verify(signed_token(private_key))
        clock.now += 301
        hanging = asyncio.create_task(verifier.verify(signed_token(private_key)))
        await asyncio.wait_for(refresh_started.wait(), timeout=1)
        # Refresh in flight: another request is served from the stale cache at once.
        await asyncio.wait_for(verifier.verify(signed_token(private_key)), timeout=1)
        assert not hanging.done()
        release.set()
        await hanging  # the refreshing request itself also falls back to stale keys
    assert len(calls) == 2


@pytest.mark.parametrize("value", ["-1", "86401"])
def test_stale_grace_is_bounded(value: str) -> None:
    with pytest.raises(ValidationError):
        oidc_settings(oidc_jwks_max_stale_seconds=value)


def test_oidc_access_token_is_required_and_project_membership_is_enforced(
    private_key: rsa.RSAPrivateKey,
    jwks: dict[str, Any],
) -> None:
    settings = oidc_settings()
    app = create_app(settings)
    projects: dict[UUID, ResearchProject] = {}
    memberships = FakeMembershipRepository()
    audits = FakeAccessAuditRepository()

    def factory() -> FakeUnitOfWork:
        return FakeUnitOfWork(projects, memberships=memberships, access_audit=audits)

    app.dependency_overrides[get_uow_factory] = lambda: factory
    token = signed_token(private_key)
    other = signed_token(private_key, {"sub": "other-researcher"})

    with TestClient(app) as test_client:
        # Replace managed real transport with deterministic, offline JWKS.
        app.state.oidc_verifier = OidcAccessTokenVerifier(settings, mock_client(jwks))
        assert test_client.get("/api/v1/projects").status_code == 401
        assert (
            test_client.get(
                "/api/v1/projects", headers={"Authorization": "Bearer not-a-jwt"}
            ).status_code
            == 401
        )
        owned = test_client.post(
            "/api/v1/projects",
            json={"title": "Owned OIDC project", "domain": "academic"},
            headers={"Authorization": "Bearer " + token},
        )
        assert owned.status_code == 201, owned.text
        project_id = owned.json()["id"]
        assert (
            test_client.get(
                "/api/v1/projects", headers={"Authorization": "Bearer " + token}
            ).json()[0]["id"]
            == project_id
        )
        assert (
            test_client.get(
                f"/api/v1/projects/{project_id}",
                headers={"Authorization": "Bearer " + other},
            ).status_code
            == 404
        )
        assert (
            test_client.get("/api/v1/projects", headers={"Authorization": "Bearer " + other}).json()
            == []
        )
    assert any(a.outcome == "denied" for a in audits.events)


def test_signed_oidc_users_can_grant_and_revoke_scoped_project_access(
    private_key: rsa.RSAPrivateKey,
    jwks: dict[str, Any],
) -> None:
    """Real RS256 JWT verification is applied to all membership API requests."""
    app = create_app(oidc_settings())
    projects: dict[UUID, ResearchProject] = {}
    memberships = FakeMembershipRepository()
    audits = FakeAccessAuditRepository()

    def factory() -> FakeUnitOfWork:
        return FakeUnitOfWork(projects, memberships=memberships, access_audit=audits)

    app.dependency_overrides[get_uow_factory] = lambda: factory
    owner_token = signed_token(private_key, {"sub": "owner"})
    member_token = signed_token(private_key, {"sub": "member"})
    forged_audience = signed_token(private_key, {"sub": "owner", "aud": "untrusted-web-client"})
    owner_headers = {"Authorization": "Bearer " + owner_token}
    member_headers = {"Authorization": "Bearer " + member_token}
    member_key = stable_subject_key(ISSUER, "member")
    owner_key = stable_subject_key(ISSUER, "owner")

    with TestClient(app) as client:
        app.state.oidc_verifier = OidcAccessTokenVerifier(oidc_settings(), mock_client(jwks))
        assert client.get("/api/v1/identity", headers=owner_headers).json() == {
            "principal_key": owner_key,
            "kind": "oidc_user",
        }
        assert client.get("/api/v1/identity", headers=member_headers).json() == {
            "principal_key": member_key,
            "kind": "oidc_user",
        }
        assert client.get("/api/v1/identity").status_code == 401
        assert (
            client.get(
                "/api/v1/identity", headers={"Authorization": "Bearer " + forged_audience}
            ).status_code
            == 401
        )

        created = client.post(
            "/api/v1/projects",
            headers=owner_headers,
            json={"title": "Signed OIDC team isolation", "domain": "academic"},
        )
        assert created.status_code == 201, created.text
        project_id = created.json()["id"]
        members_path = f"/api/v1/projects/{project_id}/memberships"
        project_path = f"/api/v1/projects/{project_id}"

        assert client.get(project_path, headers=member_headers).status_code == 404
        assert client.get(members_path, headers=member_headers).status_code == 404
        # No untrusted header can replace the subject of a cryptographically
        # verified JWT.
        attacker_headers = {**member_headers, "x-principal-key": owner_key}
        assert client.get(members_path, headers=attacker_headers).status_code == 404
        assert (
            client.put(
                f"{members_path}/{owner_key}", headers=owner_headers, json={"role": "viewer"}
            ).status_code
            == 409
        )

        grant = client.put(
            f"{members_path}/{member_key}", headers=owner_headers, json={"role": "viewer"}
        )
        assert grant.status_code == 200, grant.text
        assert client.get(project_path, headers=member_headers).status_code == 200
        assert client.get(members_path, headers=member_headers).status_code == 404
        assert (
            client.put(
                f"{members_path}/{owner_key}", headers=member_headers, json={"role": "owner"}
            ).status_code
            == 404
        )

        removed = client.delete(f"{members_path}/{member_key}", headers=owner_headers)
        assert removed.status_code == 204
        assert client.get(project_path, headers=member_headers).status_code == 404
        assert client.get("/api/v1/projects", headers=member_headers).json() == []
        assert client.get(project_path, headers=owner_headers).status_code == 200

    assert any(
        event.action == "membership.revoke" and event.outcome == "allowed"
        for event in audits.events
    )
