"""Authenticated API rate limits; untrusted client-supplied identity is ignored.

High-cost routes (AI calls, PDF parsing) consume a separate, tighter quota in
addition to the per-principal total quota. A route opts in explicitly with
``dependencies=[high_cost()]``; nothing is inferred from the URL text or the
HTTP method. Health probes are unmetered.
"""

import logging
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.dependencies.models import Dependant
from fastapi.params import Depends as DependsParam
from fastapi.routing import APIRoute

from evidenceos.domain.entities.access import Principal
from evidenceos.domain.ports.rate_limits import RateLimitStore
from evidenceos.infrastructure.config import Settings
from evidenceos.presentation.api.security import validate_service_credential

logger = logging.getLogger(__name__)


class _HighCostMarker:
    """No-op dependency whose presence marks a route as high cost."""

    def __repr__(self) -> str:
        return "high_cost()"

    async def __call__(self) -> None:
        return None


_HIGH_COST = _HighCostMarker()


def high_cost() -> DependsParam:
    """Declare that a route consumes the tighter high-cost quota."""
    return DependsParam(_HIGH_COST)


def _declares_high_cost(dependant: Dependant) -> bool:
    return any(sub.call is _HIGH_COST or _declares_high_cost(sub) for sub in dependant.dependencies)


def is_high_cost_route(route: APIRoute) -> bool:
    return _declares_high_cost(route.dependant)


def is_high_cost_request(request: Request) -> bool:
    route = request.scope.get("route")
    if not isinstance(route, APIRoute):
        # Unknown routing state: charge the stricter quota rather than none.
        logger.error(
            "security.rate_limit_route_unresolved request_id=%s",
            getattr(request.state, "request_id", "unknown"),
        )
        return True
    return is_high_cost_route(route)


async def enforce_research_rate_limit(
    request: Request,
    principal: Annotated[Principal, Depends(validate_service_credential)],
) -> None:
    settings: Settings = request.app.state.settings
    if not settings.rate_limit_enabled:
        return
    store: RateLimitStore = request.app.state.rate_limiter
    try:
        result = await store.consume(
            principal.key,
            maximum=settings.rate_limit_requests_per_minute,
            expensive_maximum=settings.rate_limit_expensive_per_minute,
            expensive=is_high_cost_request(request),
        )
    except Exception:  # noqa: BLE001 - storage errors must fail closed
        logger.error(
            "security.rate_limit_unavailable request_id=%s",
            getattr(request.state, "request_id", "unknown"),
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Rate limiting temporarily unavailable",
            headers={"Retry-After": "5", "Cache-Control": "no-store"},
        ) from None
    if not result.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests",
            headers={
                "Retry-After": str(max(1, result.retry_after_seconds)),
                "Cache-Control": "no-store",
            },
        )
