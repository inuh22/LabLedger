"""REST API endpoints for scheduled maintenance windows."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.dependencies import AuthContext, require_api_permission
from app.schemas.common import MessageResponse, PaginatedResponse
from app.schemas.maintenance import (
    MaintenanceCreatePayload,
    MaintenanceRead,
    MaintenanceUpdatePayload,
)
from app.services import maintenance_service

router = APIRouter(prefix="/maintenance", tags=["maintenance"])


@router.get("", response_model=PaginatedResponse[MaintenanceRead])
def api_list_maintenance(
    _auth: Annotated[AuthContext, Depends(require_api_permission("maintenance:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    upcoming_only: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> PaginatedResponse[MaintenanceRead]:
    """List scheduled maintenance windows with optional filters and pagination."""
    result = maintenance_service.list_maintenance_windows(
        db,
        q=q,
        status=status_filter,
        upcoming_only=upcoming_only,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse[MaintenanceRead](
        items=[MaintenanceRead.model_validate(m) for m in result["items"]],
        total=result["total"],
        page=result["page"],
        page_size=result["page_size"],
        total_pages=result["total_pages"],
    )


@router.post("", response_model=MaintenanceRead, status_code=status.HTTP_201_CREATED)
def api_create_maintenance(
    payload: MaintenanceCreatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("maintenance:write"))],
    db: Annotated[Session, Depends(get_db)],
) -> MaintenanceRead:
    """Schedule a maintenance window with time-range and conflict validation."""
    mnt = maintenance_service.create_maintenance(
        db,
        **payload.model_dump(),
        actor=auth.user,
        ip_address=auth.ip_address,
    )
    return MaintenanceRead.model_validate(mnt)


@router.get("/{maintenance_id}", response_model=MaintenanceRead)
def api_get_maintenance(
    maintenance_id: int,
    _auth: Annotated[AuthContext, Depends(require_api_permission("maintenance:read"))],
    db: Annotated[Session, Depends(get_db)],
) -> MaintenanceRead:
    """Fetch a single maintenance window by ID."""
    return MaintenanceRead.model_validate(maintenance_service.get_maintenance_by_id(db, maintenance_id))


@router.patch("/{maintenance_id}", response_model=MaintenanceRead)
def api_update_maintenance(
    maintenance_id: int,
    payload: MaintenanceUpdatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("maintenance:write"))],
    db: Annotated[Session, Depends(get_db)],
) -> MaintenanceRead:
    """Update a maintenance window with conflict and range re-validation."""
    updates = payload.model_dump(exclude_unset=True)
    mnt = maintenance_service.update_maintenance(
        db,
        maintenance_id,
        **updates,
        actor=auth.user,
        ip_address=auth.ip_address,
    )
    return MaintenanceRead.model_validate(mnt)


@router.delete("/{maintenance_id}", response_model=MessageResponse)
def api_delete_maintenance(
    maintenance_id: int,
    auth: Annotated[AuthContext, Depends(require_api_permission("maintenance:write"))],
    db: Annotated[Session, Depends(get_db)],
) -> MessageResponse:
    """Delete a maintenance window."""
    maintenance_service.delete_maintenance(
        db, maintenance_id, actor=auth.user, ip_address=auth.ip_address
    )
    return MessageResponse(message=f"Maintenance window #{maintenance_id} deleted.")
