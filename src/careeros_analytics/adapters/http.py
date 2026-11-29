import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Protocol
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint

from careeros_analytics.adapters.events import LifecycleEvent
from careeros_analytics.application.ingestion import Actor, Forbidden, IngestLifecycle
from careeros_analytics.application.ports import ReplayConflict, StorageUnavailable
from careeros_analytics.application.reporting import InvalidPeriod, ReadFunnel
from careeros_analytics.application.startup import StartAnalytics
from careeros_analytics.domain.funnel import FunnelReport, Period

logger = logging.getLogger("careeros.analytics")


class Identity(Protocol):
    def verify(self, token: str) -> Actor: ...


class AuthenticationRequired(Exception):
    pass


class EventIdMismatch(Exception):
    pass


FAILURES: dict[type[Exception], tuple[int, str, str]] = {
    AuthenticationRequired: (401, "AUTHENTICATION_REQUIRED", "A valid access token is required."),
    Forbidden: (403, "FORBIDDEN", "This actor cannot perform the requested operation."),
    InvalidPeriod: (
        422,
        "INVALID_FUNNEL_PERIOD",
        "Provide a start date before the exclusive end date.",
    ),
    EventIdMismatch: (422, "EVENT_ID_MISMATCH", "The path and envelope event IDs must match."),
    ReplayConflict: (409, "LIFECYCLE_EVENT_CONFLICT", "This fact conflicts with a recorded event."),
    StorageUnavailable: (503, "UNAVAILABLE", "Analytics storage is temporarily unavailable."),
}


def correlation(request: Request) -> UUID:
    values = request.headers.getlist("x-correlation-id")
    if len(values) == 1:
        try:
            return UUID(values[0])
        except ValueError:
            return uuid4()
    return uuid4()


def problem(request: Request, status: int, code: str, detail: str) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse(
        {
            "type": f"urn:careeros:problem:{code.lower().replace('_', '-')}",
            "title": code.replace("_", " ").capitalize(),
            "status": status,
            "detail": detail,
            "instance": f"urn:uuid:{uuid4()}",
            "code": code,
            "correlationId": str(request.state.correlation_id),
        },
        status_code=status,
        headers=headers,
        media_type="application/problem+json",
    )


def create_app(
    ingestion: IngestLifecycle,
    startup: StartAnalytics,
    identity: Identity,
    close: Callable[[], None],
    *,
    reporting: ReadFunnel,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            startup.run()
            app.state.ready = True
            yield
        finally:
            app.state.ready = False
            close()

    app = FastAPI(
        title="CareerOS Analytics",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.ready = False

    async def known_failure(request: Request, exc: Exception) -> Response:
        return problem(request, *FAILURES[type(exc)])

    for failure in FAILURES:
        app.add_exception_handler(failure, known_failure)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, error: RequestValidationError) -> Response:
        if any(item["type"] == "json_invalid" for item in error.errors()):
            return problem(request, 400, "MALFORMED_JSON", "Provide a valid JSON envelope.")
        detail = (
            "Provide valid reporting dates."
            if request.method == "GET"
            else "Provide a supported lifecycle envelope."
        )
        return problem(request, 422, "VALIDATION_FAILED", detail)

    @app.exception_handler(HTTPException)
    async def http_failure(request: Request, error: HTTPException) -> Response:
        return problem(request, error.status_code, "HTTP_ERROR", "The request cannot be served.")

    @app.middleware("http")
    async def observed(request: Request, call_next: RequestResponseEndpoint) -> Response:
        request.state.correlation_id = correlation(request)
        try:
            response = await call_next(request)
        except Exception:
            response = problem(
                request, 500, "INTERNAL_ERROR", "Analytics could not serve the request."
            )
        response.headers["X-Correlation-ID"] = str(request.state.correlation_id)
        response.headers["Cache-Control"] = "no-store"
        logger.info(
            json.dumps(
                {
                    "service": "analytics",
                    "correlationId": str(request.state.correlation_id),
                    "status": response.status_code,
                },
                separators=(",", ":"),
            )
        )
        return response

    def authenticate(request: Request) -> Actor:
        headers = request.headers.getlist("authorization")
        if len(headers) != 1:
            raise AuthenticationRequired
        scheme, _, token = headers[0].partition(" ")
        if scheme.casefold() != "bearer" or not token or any(char.isspace() for char in token):
            raise AuthenticationRequired
        try:
            return identity.verify(token)
        except ValueError:
            raise AuthenticationRequired from None

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    def ready(request: Request) -> JSONResponse:
        if app.state.ready:
            return JSONResponse({"status": "ready"})
        return problem(request, 503, "UNAVAILABLE", "Analytics is starting.")

    @app.get("/v1/analytics/funnel")
    def funnel(
        actor: Annotated[Actor, Depends(authenticate)],
        start: Annotated[str, Query(alias="from", pattern=r"^\d{4}-\d{2}-\d{2}$")],
        end: Annotated[str, Query(alias="to", pattern=r"^\d{4}-\d{2}-\d{2}$")],
    ) -> FunnelReport:
        try:
            period = Period(start=date.fromisoformat(start), end=date.fromisoformat(end))
        except ValueError:
            raise InvalidPeriod from None
        return reporting.report(actor, period)

    @app.put("/v1/internal/lifecycle-events/{event_id}", status_code=204)
    def ingest(
        event_id: UUID,
        event: LifecycleEvent,
        actor: Annotated[Actor, Depends(authenticate)],
    ) -> Response:
        if event.id != event_id:
            raise EventIdMismatch
        replayed = ingestion.record(actor, event.observation())
        return Response(
            status_code=204, headers={"Idempotency-Replayed": "true"} if replayed else {}
        )

    return app
