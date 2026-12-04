from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import get_settings, templates
from app.database.session import get_engine
from app.middleware.security_headers import SecurityHeadersMiddleware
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
    debug=_settings.DEBUG,
    docs_url="/docs" if is_dev else None,
    redoc_url="/redoc" if is_dev else None,
    openapi_url="/openapi.json" if is_dev else None,
    lifespan=lifespan,
)

app.add_middleware(SecurityHeadersMiddleware)


@app.get("/healthz", include_in_schema=False)
def healthz() -> dict[str, str]:
    """Process liveness probe (zero database or external I/O)."""
    return {"status": "ok"}


@app.exception_handler(404)
async def not_found_handler(request: Request, exc: StarletteHTTPException):
    path = request.url.path
    is_api = path == "/api" or path.startswith("/api/")
    if get_settings().APP_ENV == "production" and not is_api:
        return templates.TemplateResponse(
            request=request,
            name="pages/404.html",
            context={},
            status_code=404,
        )
    return JSONResponse({"detail": getattr(exc, "detail", "Not Found")}, status_code=404)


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

app.include_router(build_web_router())
