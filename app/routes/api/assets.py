"""REST API endpoints for infrastructure assets."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.dependencies import AuthContext, require_api_permission
from app.schemas.asset import AssetCreatePayload, AssetRead, AssetUpdatePayload
from app.schemas.common import MessageResponse, PaginatedResponse
from app.services import asset_service

router = APIRouter(prefix="/assets", tags=["assets"])


@router.get("", response_model=PaginatedResponse[AssetRead])
def api_list_assets(
    _auth: Annotated[AuthContext, Depends(require_api_permission("assets:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    asset_type: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    location_id: int | None = None,
    sort_by: str = "name",
    sort_dir: str = "asc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> PaginatedResponse[AssetRead]:
    """Search, filter, sort, and paginate infrastructure assets."""
    result = asset_service.list_assets(
        db,
        q=q,
        asset_type=asset_type,
        status=status_filter,
        location_id=location_id,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse[AssetRead](
        items=[AssetRead.model_validate(a) for a in result["items"]],
        total=result["total"],
        page=result["page"],
        page_size=result["page_size"],
        total_pages=result["total_pages"],
    )


@router.post("", response_model=AssetRead, status_code=status.HTTP_201_CREATED)
def api_create_asset(
    payload: AssetCreatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("assets:write"))],
    db: Annotated[Session, Depends(get_db)],
) -> AssetRead:
    """Register a new infrastructure asset."""
    asset = asset_service.create_asset(
        db,
        **payload.model_dump(),
        actor=auth.user,
        client_ip=auth.ip_address,
    )
    return AssetRead.model_validate(asset)


@router.get("/{asset_id}", response_model=AssetRead)
def api_get_asset(
    asset_id: int,
    _auth: Annotated[AuthContext, Depends(require_api_permission("assets:read"))],
    db: Annotated[Session, Depends(get_db)],
) -> AssetRead:
    """Fetch a single infrastructure asset by ID."""
    return AssetRead.model_validate(asset_service.get_asset_by_id(db, asset_id))


@router.patch("/{asset_id}", response_model=AssetRead)
def api_update_asset(
    asset_id: int,
    payload: AssetUpdatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("assets:write"))],
    db: Annotated[Session, Depends(get_db)],
) -> AssetRead:
    """Partially update an infrastructure asset."""
    updates = payload.model_dump(exclude_unset=True)
    asset = asset_service.update_asset(
        db,
        asset_id,
        **updates,
        actor=auth.user,
        client_ip=auth.ip_address,
    )
    return AssetRead.model_validate(asset)


@router.delete("/{asset_id}", response_model=MessageResponse)
def api_delete_asset(
    asset_id: int,
    auth: Annotated[AuthContext, Depends(require_api_permission("assets:write"))],
    db: Annotated[Session, Depends(get_db)],
) -> MessageResponse:
    """Delete an infrastructure asset."""
    asset_service.delete_asset(db, asset_id, actor=auth.user, client_ip=auth.ip_address)
    return MessageResponse(message=f"Asset #{asset_id} deleted.")
