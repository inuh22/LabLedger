"""HTML web routes for viewing and filtering the activity audit log."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.config import templates
from app.database.session import get_db
from app.dependencies import AuthContext, build_base_context, require_web_permission
from app.services import activity_service

router = APIRouter(prefix="/activity")


@router.get("")
def activity_index(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("activity:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    action: str | None = None,
    resource_type: str | None = None,
    page: int = Query(default=1, ge=1),
):
    """Render the searchable, filterable activity audit trail."""
    result = activity_service.list_activities(
        db,
        q=q,
        action=action,
        resource_type=resource_type,
        page=page,
        page_size=auth.user.pref_page_size,
    )
    facets = activity_service.list_distinct_filters(db)
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="activity",
        page_title="Activity Logs",
        extra={
            "activities": result["items"],
            "pagination": result,
            "available_actions": facets["actions"],
            "available_resources": facets["resource_types"],
            "filters": {
                "q": q or "",
                "action": action or "",
                "resource_type": resource_type or "",
            },
        },
    )
    return templates.TemplateResponse(request=request, name="pages/activity.html", context=ctx)
