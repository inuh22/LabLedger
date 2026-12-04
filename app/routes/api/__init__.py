"""Auto-discovered JSON API router package mounted under `/api`."""

from __future__ import annotations

from fastapi import APIRouter

from app.routes import discover_routers


def build_api_router() -> APIRouter:
    """Aggregate all JSON API routers discovered in `app/routes/api/`."""
    api_router = APIRouter(prefix="/api")
    for sub_router in discover_routers(__name__, __path__):
        api_router.include_router(sub_router)
    return api_router
