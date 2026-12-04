from datetime import UTC, datetime

from fastapi import APIRouter, Request

from app.config import templates

router = APIRouter()


@router.get("/")
async def home(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="pages/index.html",
        context={},
    )


@router.get("/fragments/index")
async def index_fragment(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="fragments/home/index.html",
        context={},
    )


@router.get("/fragments/ping")
async def ping_fragment(request: Request):
    now = datetime.now(UTC).strftime("%H:%M:%S UTC")
    via_htmx = request.headers.get("HX-Request", "").lower() == "true"
    return templates.TemplateResponse(
        request=request,
        name="fragments/home/ping.html",
        context={
            "timestamp": now,
            "via_htmx": via_htmx,
        },
    )
