"""REST API endpoints for physical locations."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.dependencies import AuthContext, require_api_permission
from app.models.location import Location
from app.schemas.common import MessageResponse, PaginatedResponse
from app.schemas.location import LocationCreatePayload, LocationRead, LocationUpdatePayload
from app.services import location_service

router = APIRouter(prefix="/locations", tags=["locations"])


def _serialize_location(
    loc: Location, *, path: str | None = None, asset_count: int = 0
) -> LocationRead:
    base = LocationRead.model_validate(loc).model_dump()
    base["path"] = path
    base["asset_count"] = asset_count
    return LocationRead(**base)


@router.get("", response_model=PaginatedResponse[LocationRead])
def api_list_locations(
    _auth: Annotated[AuthContext, Depends(require_api_permission("locations:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    location_type: str | None = None,
    parent_id: int | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> PaginatedResponse[LocationRead]:
    """List physical locations with hierarchy paths and assigned asset counts."""
    result = location_service.list_locations(
        db, q=q, location_type=location_type, parent_id=parent_id, page=page, page_size=page_size
    )
    items = [
        _serialize_location(
            loc,
            path=result["paths"].get(loc.id),
            asset_count=int(result["asset_counts"].get(loc.id, 0)),
        )
        for loc in result["items"]
    ]
    return PaginatedResponse[LocationRead](
        items=items,
        total=result["total"],
        page=result["page"],
        page_size=result["page_size"],
        total_pages=result["total_pages"],
    )


@router.post("", response_model=LocationRead, status_code=status.HTTP_201_CREATED)
def api_create_location(
    payload: LocationCreatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("locations:write"))],
    db: Annotated[Session, Depends(get_db)],
) -> LocationRead:
    """Create a data center, building, room, or rack."""
    loc = location_service.create_location(
        db,
        name=payload.name,
        location_type=payload.location_type,
        code=payload.code,
        parent_id=payload.parent_id,
        address=payload.address,
        capacity_units=payload.capacity_units,
        description=payload.description,
        actor=auth.user,
        ip_address=auth.ip_address,
    )
    all_locs = {item.id: item for item in db.scalars(select(Location))}
    return _serialize_location(
        loc,
        path=location_service.build_location_path(loc, all_locs),
        asset_count=len(loc.assets),
    )


@router.get("/{location_id}", response_model=LocationRead)
def api_get_location(
    location_id: int,
    _auth: Annotated[AuthContext, Depends(require_api_permission("locations:read"))],
    db: Annotated[Session, Depends(get_db)],
) -> LocationRead:
    """Fetch a single location by ID."""
    loc = location_service.get_location_by_id(db, location_id)
    all_locs = {item.id: item for item in db.scalars(select(Location))}
    return _serialize_location(
        loc,
        path=location_service.build_location_path(loc, all_locs),
        asset_count=len(loc.assets),
    )


@router.patch("/{location_id}", response_model=LocationRead)
def api_update_location(
    location_id: int,
    payload: LocationUpdatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("locations:write"))],
    db: Annotated[Session, Depends(get_db)],
) -> LocationRead:
    """Partially update an existing location."""
    updates = payload.model_dump(exclude_unset=True)
    loc = location_service.update_location(
        db,
        location_id,
        **updates,
        actor=auth.user,
        ip_address=auth.ip_address,
    )
    all_locs = {item.id: item for item in db.scalars(select(Location))}
    return _serialize_location(
        loc,
        path=location_service.build_location_path(loc, all_locs),
        asset_count=len(loc.assets),
    )


@router.delete("/{location_id}", response_model=MessageResponse)
def api_delete_location(
    location_id: int,
    auth: Annotated[AuthContext, Depends(require_api_permission("locations:write"))],
    db: Annotated[Session, Depends(get_db)],
) -> MessageResponse:
    """Delete a location."""
    location_service.delete_location(db, location_id, actor=auth.user, ip_address=auth.ip_address)
    return MessageResponse(message=f"Location #{location_id} deleted.")
