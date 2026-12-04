"""REST API endpoints for hosted applications and services."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.dependencies import AuthContext, require_api_permission
from app.schemas.common import MessageResponse, PaginatedResponse
from app.schemas.service import ServiceCreatePayload, ServiceRead, ServiceUpdatePayload
from app.services import service_catalog_service

router = APIRouter(prefix="/services", tags=["services"])


@router.get("", response_model=PaginatedResponse[ServiceRead])
def api_list_services(
    _auth: Annotated[AuthContext, Depends(require_api_permission("services:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    environment: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    asset_id: int | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> PaginatedResponse[ServiceRead]:
    """List hosted services with host assets and dependency relations."""
    result = service_catalog_service.list_services(
        db,
        q=q,
        environment=environment,
        status=status_filter,
        asset_id=asset_id,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse[ServiceRead](
        items=[ServiceRead.model_validate(s) for s in result["items"]],
        total=result["total"],
        page=result["page"],
        page_size=result["page_size"],
        total_pages=result["total_pages"],
    )


@router.post("", response_model=ServiceRead, status_code=status.HTTP_201_CREATED)
def api_create_service(
    payload: ServiceCreatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("services:write"))],
    db: Annotated[Session, Depends(get_db)],
) -> ServiceRead:
    """Register a hosted service with optional assets and dependencies."""
    svc = service_catalog_service.create_service(
        db,
        **payload.model_dump(),
        actor=auth.user,
        ip_address=auth.ip_address,
    )
    return ServiceRead.model_validate(svc)


@router.get("/{service_id}", response_model=ServiceRead)
def api_get_service(
    service_id: int,
    _auth: Annotated[AuthContext, Depends(require_api_permission("services:read"))],
    db: Annotated[Session, Depends(get_db)],
) -> ServiceRead:
    """Fetch a single hosted service by ID."""
    return ServiceRead.model_validate(service_catalog_service.get_service_by_id(db, service_id))


@router.patch("/{service_id}", response_model=ServiceRead)
def api_update_service(
    service_id: int,
    payload: ServiceUpdatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("services:write"))],
    db: Annotated[Session, Depends(get_db)],
) -> ServiceRead:
    """Partially update a hosted service, its assets, or its dependencies."""
    updates = payload.model_dump(exclude_unset=True)
    svc = service_catalog_service.update_service(
        db,
        service_id,
        **updates,
        actor=auth.user,
        ip_address=auth.ip_address,
    )
    return ServiceRead.model_validate(svc)


@router.delete("/{service_id}", response_model=MessageResponse)
def api_delete_service(
    service_id: int,
    auth: Annotated[AuthContext, Depends(require_api_permission("services:write"))],
    db: Annotated[Session, Depends(get_db)],
) -> MessageResponse:
    """Delete a hosted service."""
    service_catalog_service.delete_service(
        db, service_id, actor=auth.user, ip_address=auth.ip_address
    )
    return MessageResponse(message=f"Service #{service_id} deleted.")
