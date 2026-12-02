"""Explicit per-route project permissions; identity is issued by trusted auth infrastructure.

Every route whose path contains ``{project_id}`` must declare the action it
requires with ``dependencies=[project_permission(ProjectAction.X)]``. The
required action is never inferred from the URL text or HTTP method.
``assert_project_routes_authorized`` refuses to build an application in which a
project-scoped route has no declaration, so a new route cannot silently fall
back to a weaker permission.
"""

from collections.abc import Iterable, Iterator
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Request
from fastapi.dependencies.models import Dependant
from fastapi.params import Depends as DependsParam
from fastapi.routing import APIRoute
from starlette.routing import Route, WebSocketRoute

from evidenceos.application.use_cases.access import EnforceProjectAccess
from evidenceos.domain.entities.access import Principal, ProjectAction
from evidenceos.domain.ports.repositories import UnitOfWorkFactory
from evidenceos.presentation.api.dependencies import get_uow_factory
from evidenceos.presentation.api.security import validate_service_credential


class RequireProjectAction:
    """FastAPI dependency enforcing one declared action on the path's project."""

    def __init__(self, action: ProjectAction) -> None:
        self.action = action

    def __repr__(self) -> str:
        return f"RequireProjectAction({self.action.value})"

    async def __call__(
        self,
        request: Request,
        project_id: Annotated[UUID, Path()],
        actor: Annotated[Principal, Depends(validate_service_credential)],
        uow_factory: Annotated[UnitOfWorkFactory, Depends(get_uow_factory)],
    ) -> None:
        await EnforceProjectAccess(uow_factory).execute(
            actor,
            project_id,
            self.action,
            getattr(request.state, "request_id", ""),
        )


def project_permission(action: ProjectAction) -> DependsParam:
    """Declare the project action a route requires, e.g. ``ProjectAction.READ``."""
    return DependsParam(RequireProjectAction(action))


def _declared_actions(dependant: Dependant) -> set[ProjectAction]:
    actions: set[ProjectAction] = set()
    for sub in dependant.dependencies:
        if isinstance(sub.call, RequireProjectAction):
            actions.add(sub.call.action)
        actions |= _declared_actions(sub)
    return actions


def declared_project_actions(route: APIRoute) -> set[ProjectAction]:
    return _declared_actions(route.dependant)


def iter_api_routes(routes: Iterable[Any]) -> Iterator[APIRoute]:
    """Yield every APIRoute, descending into routers added with include_router.

    Newer FastAPI releases keep included routers as lazy wrappers exposing
    ``original_router``. Any other unrecognised route type raises instead of
    being skipped, so a framework change cannot make the startup check vacuous.
    """
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif isinstance(getattr(route, "original_router", None), APIRouter):
            yield from iter_api_routes(route.original_router.routes)
        elif type(route) in (Route, WebSocketRoute):
            continue
        else:
            raise RuntimeError(f"Cannot verify project permissions for route type {type(route)!r}")


def assert_project_routes_authorized(routes: Iterable[Any]) -> None:
    """Fail closed at startup if any project-scoped route lacks exactly one declaration."""
    problems: list[str] = []
    for route in iter_api_routes(routes):
        if "{project_id}" not in route.path:
            continue
        actions = declared_project_actions(route)
        if len(actions) != 1:
            methods = ",".join(sorted(route.methods or ()))
            problems.append(f"{methods} {route.path}: declared {sorted(actions) or 'none'}")
    if problems:
        raise RuntimeError(
            "Project routes must declare exactly one project_permission(...): "
            + "; ".join(problems)
        )
