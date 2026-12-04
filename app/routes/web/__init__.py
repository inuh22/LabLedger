from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.routes import discover_routers


def build_web_router() -> APIRouter:
    """Aggregate all HTML/HTMX routers discovered in `app/routes/web/`."""
    web_router = APIRouter(
        default_response_class=HTMLResponse,
        include_in_schema=False,
        tags=["web"],
    )
    for sub_router in discover_routers(__name__, __path__):
        web_router.include_router(sub_router)
    return web_router
