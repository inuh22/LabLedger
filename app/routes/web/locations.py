"""HTML web routes for managing data centers, buildings, rooms, and racks."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import templates
from app.core.exceptions import DomainError
from app.core.forms import parse_form_data
from app.database.session import get_db
from app.dependencies import (
    AuthContext,
    build_base_context,
    require_web_permission,
    verify_csrf,
)
from app.models.location import Location
from app.services import location_service

router = APIRouter(prefix="/locations")


@router.get("")
def locations_index(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("locations:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    location_type: str | None = None,
    page: int = Query(default=1, ge=1),
):
    """Render the physical locations inventory page."""
    result = location_service.list_locations(
        db,
        q=q,
        location_type=location_type,
        page=page,
        page_size=auth.user.pref_page_size,
    )
    all_locations = location_service.list_all_locations(db)
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="locations",
        page_title="Locations",
        extra={
            "locations": result["items"],
            "paths": result["paths"],
            "asset_counts": result["asset_counts"],
            "pagination": result,
            "all_locations": all_locations,
            "location_types": location_service.LOCATION_TYPES,
            "filters": {"q": q or "", "location_type": location_type or ""},
            "form_values": {},
            "show_create": request.query_params.get("create") == "1",
        },
    )
    return templates.TemplateResponse(request=request, name="pages/locations.html", context=ctx)


@router.post("")
async def locations_create(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("locations:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Handle creation of a new physical location."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    values = {
        "name": form.get_stripped("name"),
        "location_type": form.get_stripped("location_type") or "datacenter",
        "code": form.get_optional("code"),
        "parent_id": form.get_int("parent_id"),
        "address": form.get_optional("address"),
        "capacity_units": form.get_int("capacity_units"),
        "description": form.get_optional("description"),
    }
    try:
        loc = location_service.create_location(
            db,
            **values,
            actor=auth.user,
            ip_address=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/locations?flash={quote(f'Location {loc.name} created.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        result = location_service.list_locations(db, page=1, page_size=auth.user.pref_page_size)
        ctx = build_base_context(
            request,
            db,
            auth,
            active_nav="locations",
            page_title="Locations",
            extra={
                "locations": result["items"],
                "paths": result["paths"],
                "asset_counts": result["asset_counts"],
                "pagination": result,
                "all_locations": location_service.list_all_locations(db),
                "location_types": location_service.LOCATION_TYPES,
                "filters": {"q": "", "location_type": ""},
                "form_values": values,
                "form_error": exc.message,
                "show_create": True,
            },
        )
        return templates.TemplateResponse(
            request=request, name="pages/locations.html", context=ctx, status_code=exc.status_code
        )


@router.get("/{location_id}")
def location_detail(
    location_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("locations:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Display location details, child locations, and assigned assets."""
    loc = location_service.get_location_by_id(db, location_id)
    all_locs = {item.id: item for item in db.scalars(select(Location))}
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="locations",
        page_title=loc.name,
        extra={
            "location": loc,
            "location_path": location_service.build_location_path(loc, all_locs),
        },
    )
    return templates.TemplateResponse(request=request, name="pages/location_detail.html", context=ctx)


@router.get("/{location_id}/edit")
def location_edit_page(
    location_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("locations:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Render the location edit form."""
    loc = location_service.get_location_by_id(db, location_id)
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="locations",
        page_title=f"Edit {loc.name}",
        extra={
            "location": loc,
            "all_locations": [l for l in location_service.list_all_locations(db) if l.id != loc.id],
            "location_types": location_service.LOCATION_TYPES,
        },
    )
    return templates.TemplateResponse(request=request, name="pages/location_edit.html", context=ctx)


@router.post("/{location_id}/edit")
async def location_edit_submit(
    location_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("locations:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Save updates to an existing location."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    try:
        loc = location_service.update_location(
            db,
            location_id,
            name=form.get_stripped("name"),
            location_type=form.get_stripped("location_type"),
            code=form.get_optional("code"),
            parent_id=form.get_int("parent_id"),
            address=form.get_optional("address"),
            capacity_units=form.get_int("capacity_units"),
            description=form.get_optional("description"),
            actor=auth.user,
            ip_address=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/locations/{loc.id}?flash={quote('Location updated.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        loc = location_service.get_location_by_id(db, location_id)
        ctx = build_base_context(
            request,
            db,
            auth,
            active_nav="locations",
            page_title=f"Edit {loc.name}",
            extra={
                "location": loc,
                "all_locations": [l for l in location_service.list_all_locations(db) if l.id != loc.id],
                "location_types": location_service.LOCATION_TYPES,
                "form_error": exc.message,
            },
        )
        return templates.TemplateResponse(
            request=request, name="pages/location_edit.html", context=ctx, status_code=exc.status_code
        )


@router.post("/{location_id}/delete")
async def location_delete_submit(
    location_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("locations:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Delete a location and redirect back to the locations list."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    location_service.delete_location(db, location_id, actor=auth.user, ip_address=auth.ip_address)
    return RedirectResponse(
        url=f"/locations?flash={quote('Location deleted.')}&flash_type=success",
        status_code=303,
    )
