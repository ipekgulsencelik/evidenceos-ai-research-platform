"""Every project-scoped route declares its permission explicitly; nothing is inferred."""

from uuid import UUID, uuid4

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from starlette.routing import BaseRoute

from evidenceos.domain.entities.access import (
    Principal,
    ProjectAction,
    ProjectRole,
    stable_subject_key,
)
from evidenceos.domain.entities.project import ResearchProject
from evidenceos.infrastructure.config import Settings
from evidenceos.presentation.api.access import (
    assert_project_routes_authorized,
    declared_project_actions,
    iter_api_routes,
    project_permission,
)
from evidenceos.presentation.api.app import create_app
from evidenceos.presentation.api.dependencies import get_uow_factory
from evidenceos.presentation.api.security import validate_service_credential
from tests.fakes import FakeAccessAuditRepository, FakeMembershipRepository, FakeUnitOfWork

# Router-relative paths; the app mounts them under /api/v1.
P = "/projects/{project_id}"
L = P + "/literature/{entry_id}"

# Reviewed security contract. Adding or changing a project route requires
# updating this table deliberately.
EXPECTED: dict[tuple[str, str], ProjectAction] = {
    ("GET", P): ProjectAction.READ,
    ("POST", P + "/literature/analyze-pdf"): ProjectAction.WRITE,
    ("GET", P + "/literature"): ProjectAction.READ,
    ("GET", L): ProjectAction.READ,
    ("POST", L + "/reviews"): ProjectAction.REVIEW,
    ("GET", L + "/reviews"): ProjectAction.READ,
    ("GET", P + "/library"): ProjectAction.READ,
    ("GET", P + "/citations"): ProjectAction.READ,
    ("POST", P + "/citations"): ProjectAction.WRITE,
    ("DELETE", P + "/citations"): ProjectAction.WRITE,
    ("POST", P + "/citations/refresh"): ProjectAction.WRITE,
    ("GET", P + "/citations/history"): ProjectAction.READ,
    ("PUT", P + "/library/{entry_id}"): ProjectAction.WRITE,
    ("POST", P + "/research-gaps"): ProjectAction.WRITE,
    ("POST", P + "/semantic-gaps"): ProjectAction.WRITE,
    ("POST", L + "/methodology-review"): ProjectAction.WRITE,
    ("GET", L + "/quality-checklist"): ProjectAction.READ,
    ("POST", L + "/quality-reviews"): ProjectAction.REVIEW,
    ("GET", L + "/quality-reviews"): ProjectAction.READ,
    ("GET", P + "/access-audit"): ProjectAction.MANAGE_MEMBERS,
    ("GET", P + "/memberships"): ProjectAction.MANAGE_MEMBERS,
    ("PUT", P + "/memberships/{member_key}"): ProjectAction.MANAGE_MEMBERS,
    ("DELETE", P + "/memberships/{member_key}"): ProjectAction.MANAGE_MEMBERS,
}


def _settings() -> Settings:
    return Settings(app_env="test", database_url="postgresql+asyncpg://u:p@localhost:5432/test")


def test_project_route_permission_table_is_exact() -> None:
    actual: dict[tuple[str, str], ProjectAction] = {}
    for route in iter_api_routes(create_app(_settings()).routes):
        if "{project_id}" in route.path:
            (action,) = declared_project_actions(route)
            for method in route.methods or ():
                actual[(method, route.path)] = action
    assert actual == EXPECTED


def test_startup_check_sees_routes_added_with_include_router() -> None:
    router = APIRouter(prefix="/projects/{project_id}")

    @router.get("/secret")
    async def leak(project_id: UUID) -> None: ...

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    with pytest.raises(RuntimeError, match="/projects/{project_id}/secret"):
        assert_project_routes_authorized(app.routes)


def test_unrecognised_route_types_fail_closed() -> None:
    class OpaqueRoute(BaseRoute):
        pass

    with pytest.raises(RuntimeError, match="Cannot verify"):
        assert_project_routes_authorized([OpaqueRoute()])


def test_undeclared_project_route_fails_closed_at_startup() -> None:
    app = FastAPI()

    @app.get("/projects/{project_id}/secret")
    async def leak(project_id: UUID) -> None: ...

    with pytest.raises(RuntimeError, match="GET /projects/{project_id}/secret"):
        assert_project_routes_authorized(app.routes)


def test_conflicting_project_declarations_fail_closed() -> None:
    app = FastAPI()

    @app.get(
        "/projects/{project_id}/x",
        dependencies=[
            project_permission(ProjectAction.READ),
            project_permission(ProjectAction.WRITE),
        ],
    )
    async def ambiguous(project_id: UUID) -> None: ...

    with pytest.raises(RuntimeError, match="exactly one"):
        assert_project_routes_authorized(app.routes)


def test_routes_without_project_id_are_not_required_to_declare() -> None:
    app = FastAPI()

    @app.get("/projects")
    async def listing() -> None: ...

    assert_project_routes_authorized(app.routes)


def test_review_routes_distinguish_read_from_review_by_declaration() -> None:
    store: dict[UUID, ResearchProject] = {}
    memberships = FakeMembershipRepository()
    audit = FakeAccessAuditRepository()
    viewer = Principal(stable_subject_key("https://idp.example", "viewer"), "oidc_user")
    reviewer = Principal(stable_subject_key("https://idp.example", "reviewer"), "oidc_user")
    actor = {"current": viewer}
    app = create_app(_settings())
    app.dependency_overrides[get_uow_factory] = lambda: (
        lambda: FakeUnitOfWork(store, memberships=memberships, access_audit=audit)
    )
    app.dependency_overrides[validate_service_credential] = lambda: actor["current"]

    project_id = uuid4()
    memberships.rows[(project_id, viewer.key)] = ProjectRole.VIEWER
    memberships.rows[(project_id, reviewer.key)] = ProjectRole.REVIEWER
    reviews = f"/api/v1/projects/{project_id}/literature/{uuid4()}/reviews"

    with TestClient(app) as client:
        # Viewer: the POST requires REVIEW and is hidden as 404 before body validation.
        assert client.post(reviews, json={}).status_code == 404
        actor["current"] = reviewer
        # Reviewer passes authorization; the empty body is then rejected.
        assert client.post(reviews, json={}).status_code == 422

    review_events = [(e.actor_key, e.outcome) for e in audit.events if e.action == "review"]
    assert review_events == [(viewer.key, "denied"), (reviewer.key, "allowed")]
