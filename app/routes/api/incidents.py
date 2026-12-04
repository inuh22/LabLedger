"""REST API endpoints for incident management and incident comments."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.permissions import has_permission
from app.database.session import get_db
from app.dependencies import AuthContext, require_api_permission
from app.schemas.common import MessageResponse, PaginatedResponse
from app.schemas.incident import (
    IncidentCommentCreatePayload,
    IncidentCommentRead,
    IncidentCreatePayload,
    IncidentDetailRead,
    IncidentRead,
    IncidentUpdatePayload,
)
from app.services import incident_service

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.get("", response_model=PaginatedResponse[IncidentRead])
def api_list_incidents(
    _auth: Annotated[AuthContext, Depends(require_api_permission("incidents:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    severity: str | None = None,
    priority: str | None = None,
    assignee_id: int | None = None,
    only_open: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> PaginatedResponse[IncidentRead]:
    """List operational incidents with filtering and pagination."""
    result = incident_service.list_incidents(
        db,
        q=q,
        status=status_filter,
        severity=severity,
        priority=priority,
        assignee_id=assignee_id,
        only_open=only_open,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse[IncidentRead](
        items=[IncidentRead.model_validate(i) for i in result["items"]],
        total=result["total"],
        page=result["page"],
        page_size=result["page_size"],
        total_pages=result["total_pages"],
    )


@router.post("", response_model=IncidentDetailRead, status_code=status.HTTP_201_CREATED)
def api_create_incident(
    payload: IncidentCreatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("incidents:create"))],
    db: Annotated[Session, Depends(get_db)],
) -> IncidentDetailRead:
    """Report a new incident (Viewers can report; only Operators/Admins may pre-assign)."""
    assignee_id = payload.assignee_id if has_permission(auth.user.role, "incidents:manage") else None
    inc = incident_service.create_incident(
        db,
        title=payload.title,
        description=payload.description,
        severity=payload.severity,
        priority=payload.priority,
        assignee_id=assignee_id,
        asset_ids=payload.asset_ids,
        service_ids=payload.service_ids,
        reporter=auth.user,
        ip_address=auth.ip_address,
    )
    return IncidentDetailRead.model_validate(inc)


@router.get("/{incident_id}", response_model=IncidentDetailRead)
def api_get_incident(
    incident_id: int,
    _auth: Annotated[AuthContext, Depends(require_api_permission("incidents:read"))],
    db: Annotated[Session, Depends(get_db)],
) -> IncidentDetailRead:
    """Fetch full incident details including comments and affected assets/services."""
    return IncidentDetailRead.model_validate(incident_service.get_incident_by_id(db, incident_id))


@router.patch("/{incident_id}", response_model=IncidentDetailRead)
def api_update_incident(
    incident_id: int,
    payload: IncidentUpdatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("incidents:manage"))],
    db: Annotated[Session, Depends(get_db)],
) -> IncidentDetailRead:
    """Update incident assignment, severity, priority, status, resolution, or affected resources."""
    updates = payload.model_dump(exclude_unset=True)
    inc = incident_service.update_incident(
        db,
        incident_id,
        **updates,
        actor=auth.user,
        ip_address=auth.ip_address,
    )
    return IncidentDetailRead.model_validate(inc)


@router.delete("/{incident_id}", response_model=MessageResponse)
def api_delete_incident(
    incident_id: int,
    auth: Annotated[AuthContext, Depends(require_api_permission("incidents:manage"))],
    db: Annotated[Session, Depends(get_db)],
) -> MessageResponse:
    """Delete an incident."""
    incident_service.delete_incident(db, incident_id, actor=auth.user, ip_address=auth.ip_address)
    return MessageResponse(message=f"Incident #{incident_id} deleted.")


@router.get("/{incident_id}/comments", response_model=list[IncidentCommentRead])
def api_list_incident_comments(
    incident_id: int,
    _auth: Annotated[AuthContext, Depends(require_api_permission("incidents:read"))],
    db: Annotated[Session, Depends(get_db)],
) -> list[IncidentCommentRead]:
    """List chronological timeline updates and comments for an incident."""
    inc = incident_service.get_incident_by_id(db, incident_id)
    return [IncidentCommentRead.model_validate(c) for c in inc.comments]


@router.post(
    "/{incident_id}/comments",
    response_model=IncidentCommentRead,
    status_code=status.HTTP_201_CREATED,
)
def api_add_incident_comment(
    incident_id: int,
    payload: IncidentCommentCreatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("incidents:comment"))],
    db: Annotated[Session, Depends(get_db)],
) -> IncidentCommentRead:
    """Append a comment update to an incident."""
    comment = incident_service.add_incident_comment(
        db,
        incident_id,
        body=payload.body,
        author=auth.user,
        ip_address=auth.ip_address,
    )
    return IncidentCommentRead.model_validate(comment)
