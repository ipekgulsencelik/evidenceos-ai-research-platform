"""CORS stays in sync with the HTTP methods the API actually exposes."""

import pytest
from fastapi.testclient import TestClient

from evidenceos.infrastructure.config import Settings
from evidenceos.presentation.api.access import iter_api_routes
from evidenceos.presentation.api.app import CORS_ALLOWED_METHODS, create_app

ORIGIN = "https://research.example"


def cors_client() -> TestClient:
    settings = Settings.model_validate(
        {
            "app_env": "test",
            "database_url": "postgresql+asyncpg://u:p@h/t",
            "cors_origins": [ORIGIN],
        }
    )
    return TestClient(create_app(settings))


def test_cors_methods_equal_the_methods_routes_use() -> None:
    app = create_app(Settings(app_env="test", database_url="postgresql+asyncpg://u:p@h/t"))
    used = {
        method
        for route in iter_api_routes(app.routes)
        for method in route.methods or ()
        if method not in {"HEAD", "OPTIONS"}
    }
    assert set(CORS_ALLOWED_METHODS) == used


@pytest.mark.parametrize("method", CORS_ALLOWED_METHODS)
def test_preflight_allows_every_used_method(method: str) -> None:
    response = cors_client().options(
        "/api/v1/projects/00000000-0000-0000-0000-000000000000/memberships/" + "a" * 64,
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert method in response.headers["access-control-allow-methods"]
    assert "access-control-allow-credentials" not in response.headers


@pytest.mark.parametrize(
    ("origin", "method"), [(ORIGIN, "PATCH"), ("https://evil.example", "DELETE")]
)
def test_preflight_rejects_unused_methods_and_other_origins(origin: str, method: str) -> None:
    response = cors_client().options(
        "/api/v1/projects",
        headers={"Origin": origin, "Access-Control-Request-Method": method},
    )
    assert response.status_code == 400
    if origin == ORIGIN:
        # Starlette echoes an allowed origin even when refusing the method.
        assert method not in response.headers.get("access-control-allow-methods", "")
    else:
        assert response.headers.get("access-control-allow-origin") != origin
