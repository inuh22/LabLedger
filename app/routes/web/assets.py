"""HTML and HTMX web routes for managing infrastructure assets."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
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
from app.services import asset_service, location_service

router = APIRouter(prefix="/assets")


def _parse_optional_int(raw: str | None) -> int | None:
    """Convert an optional numeric query parameter safely."""
    if not raw or not raw.strip():
        return None
    try:
        return int(raw.strip())
    except ValueError:
        return None


def _asset_list_context(
    request: Request,
    db: Session,
    auth: AuthContext,
    *,
    q: str | None,
    asset_type: str | None,
    status: str | None,
    location_id: int | None,
    sort_by: str,
    sort_dir: str,
    page: int,
    extra: dict | None = None,
) -> dict:
    """Build shared template context for both full assets page and HTMX table fragment."""
    result = asset_service.list_assets(
        db,
        q=q,
        asset_type=asset_type,
        status=status,
        location_id=location_id,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=auth.user.pref_page_size,
    )
    payload = {
        "assets": result["items"],
        "pagination": result,
        "locations": location_service.list_all_locations(db),
        "asset_types": asset_service.ASSET_TYPES,
        "asset_statuses": asset_service.ASSET_STATUSES,
        "filters": {
            "q": q or "",
            "asset_type": asset_type or "",
            "status": status or "",
            "location_id": location_id,
            "sort_by": result["sort_by"],
            "sort_dir": result["sort_dir"],
        },
        "form_values": {},
        "show_create": request.query_params.get("create") == "1",
    }
    if extra:
        payload.update(extra)
    return build_base_context(
        request,
        db,
        auth,
        active_nav="assets",
        page_title="Infrastructure Assets",
        extra=payload,
    )


@router.get("")
def assets_index(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("assets:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    asset_type: str | None = None,
    status: str | None = None,
    location_id: str | None = None,
    sort_by: str = "name",
    sort_dir: str = "asc",
    page: int = Query(default=1, ge=1),
):
    """Render the infrastructure assets inventory page (or HTMX table fragment)."""
    parsed_loc = _parse_optional_int(location_id)
    ctx = _asset_list_context(
        request,
        db,
        auth,
        q=q,
        asset_type=asset_type,
        status=status,
        location_id=parsed_loc,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
    )
    is_htmx = request.headers.get("HX-Request", "").lower() == "true"
    template_name = "fragments/assets/table.html" if is_htmx else "pages/assets.html"
    return templates.TemplateResponse(request=request, name=template_name, context=ctx)


@router.get("/table")
def assets_table_fragment(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("assets:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    asset_type: str | None = None,
    status: str | None = None,
    location_id: str | None = None,
    sort_by: str = "name",
    sort_dir: str = "asc",
    page: int = Query(default=1, ge=1),
):
    """Return the HTMX table fragment for live searching, filtering, sorting, and pagination."""
    parsed_loc = _parse_optional_int(location_id)
    ctx = _asset_list_context(
        request,
        db,
        auth,
        q=q,
        asset_type=asset_type,
        status=status,
        location_id=parsed_loc,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
    )
    return templates.TemplateResponse(
        request=request, name="fragments/assets/table.html", context=ctx
    )


@router.post("")
async def assets_create(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("assets:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Handle creation of a new infrastructure asset."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    values = {
        "name": form.get_stripped("name"),
        "asset_tag": form.get_optional("asset_tag"),
        "asset_type": form.get_stripped("asset_type") or "physical_server",
        "hostname": form.get_stripped("hostname"),
        "ip_address": form.get_optional("ip_address"),
        "operating_system": form.get_optional("operating_system"),
        "status": form.get_stripped("status") or "active",
        "location_id": form.get_int("location_id"),
        "cpu_cores": form.get_int("cpu_cores"),
        "memory_gb": form.get_int("memory_gb"),
        "storage_gb": form.get_int("storage_gb"),
        "serial_number": form.get_optional("serial_number"),
        "description": form.get_optional("description"),
    }
    try:
        asset = asset_service.create_asset(
            db,
            **values,
            actor=auth.user,
            client_ip=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/assets/{asset.id}?flash={quote(f'Asset {asset.name} registered.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        ctx = _asset_list_context(
            request,
            db,
            auth,
            q=None,
            asset_type=None,
            status=None,
            location_id=None,
            sort_by="name",
            sort_dir="asc",
            page=1,
            extra={"form_values": values, "form_error": exc.message, "show_create": True},
        )
        return templates.TemplateResponse(
            request=request, name="pages/assets.html", context=ctx, status_code=exc.status_code
        )


@router.get("/{asset_id}")
def asset_detail(
    asset_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("assets:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Display full asset details, hosted services, incidents, and maintenance windows."""
    asset = asset_service.get_asset_by_id(db, asset_id)
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="assets",
        page_title=asset.name,
        extra={"asset": asset},
    )
    return templates.TemplateResponse(request=request, name="pages/asset_detail.html", context=ctx)


@router.get("/{asset_id}/edit")
def asset_edit_page(
    asset_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("assets:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Render the edit form for an infrastructure asset."""
    asset = asset_service.get_asset_by_id(db, asset_id)
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="assets",
        page_title=f"Edit {asset.name}",
        extra={
            "asset": asset,
            "locations": location_service.list_all_locations(db),
            "asset_types": asset_service.ASSET_TYPES,
            "asset_statuses": asset_service.ASSET_STATUSES,
        },
    )
    return templates.TemplateResponse(request=request, name="pages/asset_edit.html", context=ctx)


@router.post("/{asset_id}/edit")
async def asset_edit_submit(
    asset_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("assets:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Apply updates to an existing infrastructure asset."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    try:
        asset = asset_service.update_asset(
            db,
            asset_id,
            name=form.get_stripped("name"),
            asset_tag=form.get_optional("asset_tag"),
            asset_type=form.get_stripped("asset_type"),
            hostname=form.get_stripped("hostname"),
            ip_address=form.get_optional("ip_address"),
            operating_system=form.get_optional("operating_system"),
            status=form.get_stripped("status"),
            location_id=form.get_int("location_id"),
            cpu_cores=form.get_int("cpu_cores"),
            memory_gb=form.get_int("memory_gb"),
            storage_gb=form.get_int("storage_gb"),
            serial_number=form.get_optional("serial_number"),
            description=form.get_optional("description"),
            actor=auth.user,
            client_ip=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/assets/{asset.id}?flash={quote('Asset updated.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        asset = asset_service.get_asset_by_id(db, asset_id)
        ctx = build_base_context(
            request,
            db,
            auth,
            active_nav="assets",
            page_title=f"Edit {asset.name}",
            extra={
                "asset": asset,
                "locations": location_service.list_all_locations(db),
                "asset_types": asset_service.ASSET_TYPES,
                "asset_statuses": asset_service.ASSET_STATUSES,
                "form_error": exc.message,
            },
        )
        return templates.TemplateResponse(
            request=request, name="pages/asset_edit.html", context=ctx, status_code=exc.status_code
        )


@router.post("/{asset_id}/delete")
async def asset_delete_submit(
    asset_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("assets:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Delete an infrastructure asset and return to the inventory list."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    asset_service.delete_asset(db, asset_id, actor=auth.user, client_ip=auth.ip_address)
    return RedirectResponse(
        url=f"/assets?flash={quote('Asset deleted.')}&flash_type=success",
        status_code=303,
    )
