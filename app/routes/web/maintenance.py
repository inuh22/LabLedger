"""HTML web routes for scheduling and managing infrastructure maintenance windows."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import templates
from app.core.exceptions import DomainError, ValidationError
from app.core.forms import parse_form_data
from app.database.session import get_db
from app.dependencies import (
    AuthContext,
    build_base_context,
    require_web_permission,
    verify_csrf,
)
from app.services import (
    asset_service,
    maintenance_service,
    service_catalog_service,
    user_service,
)

router = APIRouter(prefix="/maintenance")


def _parse_datetime_local(raw: str, tz_name: str, field: str) -> datetime:
    """Parse HTML datetime-local input in the user's configured timezone into UTC."""
    cleaned = raw.strip()
    if not cleaned:
        raise ValidationError(f"{field.replace('_', ' ').title()} is required.", field=field)
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValidationError(f"Invalid date/time format for {field}.", field=field) from exc
    if parsed.tzinfo is None:
        try:
            tz = ZoneInfo(tz_name or "UTC")
        except ZoneInfoNotFoundError:
            tz = UTC
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(UTC)


@router.get("")
def maintenance_index(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("maintenance:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    status: str | None = None,
    page: int = Query(default=1, ge=1),
):
    """Render the scheduled maintenance windows page."""
    result = maintenance_service.list_maintenance_windows(
        db, q=q, status=status, page=page, page_size=auth.user.pref_page_size
    )
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="maintenance",
        page_title="Maintenance Windows",
        extra={
            "windows": result["items"],
            "pagination": result,
            "operators": user_service.list_assignable_operators(db),
            "all_assets": asset_service.list_all_assets(db),
            "all_services": service_catalog_service.list_all_services(db),
            "statuses": maintenance_service.MAINTENANCE_STATUSES,
            "filters": {"q": q or "", "status": status or ""},
            "form_values": {},
            "show_create": request.query_params.get("create") == "1",
        },
    )
    return templates.TemplateResponse(request=request, name="pages/maintenance.html", context=ctx)


@router.post("")
async def maintenance_create(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("maintenance:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Schedule a new maintenance window with range and overlap validation."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    raw_values = {
        "title": form.get_stripped("title"),
        "description": form.get_optional("description"),
        "status": form.get_stripped("status") or "scheduled",
        "start_time": form.get_stripped("start_time"),
        "end_time": form.get_stripped("end_time"),
        "assigned_to_id": form.get_int("assigned_to_id"),
        "asset_ids": form.get_int_list("asset_ids"),
        "service_ids": form.get_int_list("service_ids"),
    }
    try:
        start_dt = _parse_datetime_local(raw_values["start_time"], auth.user.pref_timezone, "start_time")
        end_dt = _parse_datetime_local(raw_values["end_time"], auth.user.pref_timezone, "end_time")
        mnt = maintenance_service.create_maintenance(
            db,
            title=raw_values["title"],
            description=raw_values["description"],
            status=raw_values["status"],
            start_time=start_dt,
            end_time=end_dt,
            assigned_to_id=raw_values["assigned_to_id"],
            asset_ids=raw_values["asset_ids"],
            service_ids=raw_values["service_ids"],
            actor=auth.user,
            ip_address=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/maintenance/{mnt.id}?flash={quote(f'Maintenance {mnt.reference} scheduled.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        result = maintenance_service.list_maintenance_windows(
            db, page=1, page_size=auth.user.pref_page_size
        )
        ctx = build_base_context(
            request,
            db,
            auth,
            active_nav="maintenance",
            page_title="Maintenance Windows",
            extra={
                "windows": result["items"],
                "pagination": result,
                "operators": user_service.list_assignable_operators(db),
                "all_assets": asset_service.list_all_assets(db),
                "all_services": service_catalog_service.list_all_services(db),
                "statuses": maintenance_service.MAINTENANCE_STATUSES,
                "filters": {"q": "", "status": ""},
                "form_values": raw_values,
                "form_error": exc.message,
                "show_create": True,
            },
        )
        return templates.TemplateResponse(
            request=request, name="pages/maintenance.html", context=ctx, status_code=exc.status_code
        )


@router.get("/{maintenance_id}")
def maintenance_detail(
    maintenance_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("maintenance:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Display maintenance window details and impacted assets/services."""
    mnt = maintenance_service.get_maintenance_by_id(db, maintenance_id)
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="maintenance",
        page_title=f"{mnt.reference} — {mnt.title}",
        extra={"window": mnt},
    )
    return templates.TemplateResponse(
        request=request, name="pages/maintenance_detail.html", context=ctx
    )


@router.get("/{maintenance_id}/edit")
def maintenance_edit_page(
    maintenance_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("maintenance:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Render the edit form for a maintenance window."""
    mnt = maintenance_service.get_maintenance_by_id(db, maintenance_id)
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="maintenance",
        page_title=f"Edit {mnt.reference}",
        extra={
            "window": mnt,
            "selected_asset_ids": {a.id for a in mnt.assets},
            "selected_service_ids": {s.id for s in mnt.services},
            "operators": user_service.list_assignable_operators(db),
            "all_assets": asset_service.list_all_assets(db),
            "all_services": service_catalog_service.list_all_services(db),
            "statuses": maintenance_service.MAINTENANCE_STATUSES,
        },
    )
    return templates.TemplateResponse(
        request=request, name="pages/maintenance_edit.html", context=ctx
    )


@router.post("/{maintenance_id}/edit")
async def maintenance_edit_submit(
    maintenance_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("maintenance:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Apply updates to a maintenance window with conflict re-validation."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    try:
        start_dt = _parse_datetime_local(form.get_stripped("start_time"), auth.user.pref_timezone, "start_time")
        end_dt = _parse_datetime_local(form.get_stripped("end_time"), auth.user.pref_timezone, "end_time")
        mnt = maintenance_service.update_maintenance(
            db,
            maintenance_id,
            title=form.get_stripped("title"),
            description=form.get_optional("description"),
            status=form.get_stripped("status"),
            start_time=start_dt,
            end_time=end_dt,
            assigned_to_id=form.get_int("assigned_to_id"),
            asset_ids=form.get_int_list("asset_ids"),
            service_ids=form.get_int_list("service_ids"),
            actor=auth.user,
            ip_address=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/maintenance/{mnt.id}?flash={quote('Maintenance window updated.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        mnt = maintenance_service.get_maintenance_by_id(db, maintenance_id)
        ctx = build_base_context(
            request,
            db,
            auth,
            active_nav="maintenance",
            page_title=f"Edit {mnt.reference}",
            extra={
                "window": mnt,
                "selected_asset_ids": set(form.get_int_list("asset_ids")),
                "selected_service_ids": set(form.get_int_list("service_ids")),
                "operators": user_service.list_assignable_operators(db),
                "all_assets": asset_service.list_all_assets(db),
                "all_services": service_catalog_service.list_all_services(db),
                "statuses": maintenance_service.MAINTENANCE_STATUSES,
                "form_error": exc.message,
            },
        )
        return templates.TemplateResponse(
            request=request, name="pages/maintenance_edit.html", context=ctx, status_code=exc.status_code
        )


@router.post("/{maintenance_id}/delete")
async def maintenance_delete_submit(
    maintenance_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("maintenance:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Delete a maintenance window."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    maintenance_service.delete_maintenance(
        db, maintenance_id, actor=auth.user, ip_address=auth.ip_address
    )
    return RedirectResponse(
        url=f"/maintenance?flash={quote('Maintenance window deleted.')}&flash_type=success",
        status_code=303,
    )
