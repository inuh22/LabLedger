"""REST API endpoint for querying immutable activity audit logs."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.dependencies import AuthContext, require_api_permission
from app.schemas.activity import ActivityLogRead
from app.schemas.common import PaginatedResponse
from app.services import activity_service

router = APIRouter(prefix="/activity", tags=["activity"])


@router.get("", response_model=PaginatedResponse[ActivityLogRead])
def api_list_activity(
    _auth: Annotated[AuthContext, Depends(require_api_permission("activity:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    action: str | None = None,
    resource_type: str | None = None,
    actor_id: int | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> PaginatedResponse[ActivityLogRead]:
    """Query activity audit logs with filtering and pagination."""
    result = activity_service.list_activities(
        db,
        q=q,
        action=action,
        resource_type=resource_type,
        actor_id=actor_id,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse[ActivityLogRead](
        items=[ActivityLogRead.model_validate(item) for item in result["items"]],
        total=result["total"],
        page=result["page"],
        page_size=result["page_size"],
        total_pages=result["total_pages"],
    )
