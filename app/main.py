"""FastAPI application entry point for LabLedger."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import get_settings, templates
from app.core.exceptions import DomainError
from app.database.session import get_engine
from app.dependencies import WebRedirectRequired, build_base_context, get_optional_auth
from app.middleware.csrf import SameOriginCSRFMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.routes.api import build_api_router
from app.routes.web import build_web_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Dispose lazily initialized database connection pools cleanly on shutdown."""
    try:
        yield
    finally:
        if get_engine.cache_info().currsize > 0:
            get_engine().dispose()


_settings = get_settings()
is_dev = _settings.APP_ENV == "development"

app = FastAPI(
    title="LabLedger API",
    description="Self-hosted Infrastructure Inventory and Incident Management System.",
    version="1.0.0",
    debug=_settings.DEBUG,
    docs_url="/docs" if is_dev else None,
    redoc_url="/redoc" if is_dev else None,
    openapi_url="/openapi.json" if is_dev else None,
    lifespan=lifespan,
)

# Pure-ASGI middleware (LIFO execution: SecurityHeaders wraps outermost).
app.add_middleware(SameOriginCSRFMiddleware)
app.add_middleware(SecurityHeadersMiddleware)


@app.get("/healthz", include_in_schema=False)
def healthz() -> dict[str, str]:
    """Process liveness probe (zero database or external I/O)."""
    return {"status": "ok"}


@app.exception_handler(WebRedirectRequired)
async def web_redirect_handler(_request: Request, exc: WebRedirectRequired):
    """Redirect unauthenticated HTML/HTMX requests to the login screen."""
    return RedirectResponse(url=exc.location, status_code=303)


@app.exception_handler(DomainError)
async def domain_error_handler(request: Request, exc: DomainError):
    """Translate domain exceptions into RFC 9457 Problem Details on `/api` or clean HTML errors."""
    path = request.url.path
    is_api = path == "/api" or path.startswith("/api/")
    if is_api:
        payload: dict[str, object] = {
            "type": "about:blank",
            "title": exc.title,
            "status": exc.status_code,
            "detail": exc.message,
        }
        if exc.field:
            payload["field"] = exc.field
        return JSONResponse(
            payload,
            status_code=exc.status_code,
            media_type="application/problem+json",
        )

    if exc.status_code == 403:
        from app.database.session import get_session_factory

        db = get_session_factory()()
        try:
            auth = get_optional_auth(request, db)
            ctx = build_base_context(
                request,
                db,
                auth,
                active_nav="",
                page_title="Access Denied",
                extra={"detail": exc.message},
            )
            return templates.TemplateResponse(
                request=request, name="pages/403.html", context=ctx, status_code=403
            )
        finally:
            db.close()

    if exc.status_code == 404:
        return templates.TemplateResponse(
            request=request, name="pages/404.html", context={}, status_code=404
        )

    return PlainTextResponse(exc.message, status_code=exc.status_code)


@app.exception_handler(404)
async def not_found_handler(request: Request, exc: StarletteHTTPException):
    """Serve JSON Problem Details on `/api` and a styled 404 page on web routes."""
    path = request.url.path
    is_api = path == "/api" or path.startswith("/api/")
    if is_api:
        return JSONResponse(
            {
                "type": "about:blank",
                "title": "Not Found",
                "status": 404,
                "detail": getattr(exc, "detail", "Not Found"),
            },
            status_code=404,
            media_type="application/problem+json",
        )
    return templates.TemplateResponse(
        request=request,
        name="pages/404.html",
        context={},
        status_code=404,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Fail-closed 500 handler returning RFC 9457 Problem Details on `/api` without leaking internals."""
    incident_id = str(uuid.uuid4())
    logger.exception("Unhandled error [%s] on %s %s", incident_id, request.method, request.url.path)
    if get_settings().DEBUG:
        raise exc

    path = request.url.path
    is_api = path == "/api" or path.startswith("/api/")
    if is_api:
        return JSONResponse(
            {
                "type": "about:blank",
                "title": "Internal Server Error",
                "status": 500,
                "detail": "An unexpected error occurred.",
                "instance": f"urn:incident:{incident_id}",
            },
            status_code=500,
            media_type="application/problem+json",
        )
    return PlainTextResponse(
        f"Internal Server Error (incident: {incident_id})",
        status_code=500,
    )


app.mount(
    "/static",
    StaticFiles(directory="static"),
    name="static",
)

app.include_router(build_api_router())
app.include_router(build_web_router())
