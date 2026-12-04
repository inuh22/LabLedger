"""HTML web route for the live LabLedger operational dashboard."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.config import templates
from app.database.session import get_db
from app.dependencies import AuthContext, build_base_context, require_web_permission
from app.services import dashboard_service

router = APIRouter()


@router.get("/")
def dashboard_home(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("dashboard:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Render the operational overview dashboard using live database statistics."""
    overview = dashboard_service.get_dashboard_overview(db)
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="dashboard",
        page_title="Operational Dashboard",
        extra={"overview": overview},
    )
    return templates.TemplateResponse(request=request, name="pages/index.html", context=ctx)
