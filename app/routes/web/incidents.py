"""HTML and HTMX web routes for incident reporting, management, and timeline comments."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import templates
from app.core.exceptions import DomainError
from app.core.forms import parse_form_data
from app.core.permissions import has_permission
from app.database.session import get_db
from app.dependencies import (
    AuthContext,
    build_base_context,
    require_web_permission,
    verify_csrf,
)
from app.services import (
    asset_service,
    incident_service,
    service_catalog_service,
    user_service,
)

router = APIRouter(prefix="/incidents")


def _parse_optional_int(raw: str | None) -> int | None:
    if not raw or not raw.strip():
        return None
    try:
        return int(raw.strip())
    except ValueError:
        return None


@router.get("")
def incidents_index(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("incidents:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    status: str | None = None,
    severity: str | None = None,
    priority: str | None = None,
    assignee_id: str | None = None,
    page: int = Query(default=1, ge=1),
):
    """Render the operational incidents desk."""
    parsed_assignee = _parse_optional_int(assignee_id)
    result = incident_service.list_incidents(
        db,
        q=q,
        status=status,
        severity=severity,
        priority=priority,
        assignee_id=parsed_assignee,
        page=page,
        page_size=auth.user.pref_page_size,
    )
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="incidents",
        page_title="Incidents",
        extra={
            "incidents": result["items"],
            "pagination": result,
            "operators": user_service.list_assignable_operators(db),
            "all_assets": asset_service.list_all_assets(db),
            "all_services": service_catalog_service.list_all_services(db),
            "severities": incident_service.INCIDENT_SEVERITIES,
            "priorities": incident_service.INCIDENT_PRIORITIES,
            "statuses": incident_service.INCIDENT_STATUSES,
            "filters": {
                "q": q or "",
                "status": status or "",
                "severity": severity or "",
                "priority": priority or "",
                "assignee_id": parsed_assignee,
            },
            "form_values": {},
            "show_create": request.query_params.get("create") == "1",
        },
    )
    return templates.TemplateResponse(request=request, name="pages/incidents.html", context=ctx)


@router.post("")
async def incidents_create(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("incidents:create"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Report a new incident and redirect to its detail/timeline view."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    assignee_id = (
        form.get_int("assignee_id")
        if has_permission(auth.user.role, "incidents:manage")
        else None
    )
    values = {
        "title": form.get_stripped("title"),
        "description": form.get_stripped("description"),
        "severity": form.get_stripped("severity") or "medium",
        "priority": form.get_stripped("priority") or "p3",
        "assignee_id": assignee_id,
        "asset_ids": form.get_int_list("asset_ids"),
        "service_ids": form.get_int_list("service_ids"),
    }
    try:
        inc = incident_service.create_incident(
            db,
            **values,
            reporter=auth.user,
            ip_address=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/incidents/{inc.id}?flash={quote(f'Incident {inc.reference} reported.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        result = incident_service.list_incidents(db, page=1, page_size=auth.user.pref_page_size)
        ctx = build_base_context(
            request,
            db,
            auth,
            active_nav="incidents",
            page_title="Incidents",
            extra={
                "incidents": result["items"],
                "pagination": result,
                "operators": user_service.list_assignable_operators(db),
                "all_assets": asset_service.list_all_assets(db),
                "all_services": service_catalog_service.list_all_services(db),
                "severities": incident_service.INCIDENT_SEVERITIES,
                "priorities": incident_service.INCIDENT_PRIORITIES,
                "statuses": incident_service.INCIDENT_STATUSES,
                "filters": {"q": "", "status": "", "severity": "", "priority": "", "assignee_id": None},
                "form_values": values,
                "form_error": exc.message,
                "show_create": True,
            },
        )
        return templates.TemplateResponse(
            request=request, name="pages/incidents.html", context=ctx, status_code=exc.status_code
        )


@router.get("/{incident_id}")
def incident_detail(
    incident_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("incidents:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Display incident details, affected assets/services, triage controls, and comments."""
    inc = incident_service.get_incident_by_id(db, incident_id)
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="incidents",
        page_title=f"{inc.reference} — {inc.title}",
        extra={
            "incident": inc,
            "selected_asset_ids": {a.id for a in inc.assets},
            "selected_service_ids": {s.id for s in inc.services},
            "operators": user_service.list_assignable_operators(db),
            "all_assets": asset_service.list_all_assets(db),
            "all_services": service_catalog_service.list_all_services(db),
            "severities": incident_service.INCIDENT_SEVERITIES,
            "priorities": incident_service.INCIDENT_PRIORITIES,
            "statuses": incident_service.INCIDENT_STATUSES,
        },
    )
    return templates.TemplateResponse(
        request=request, name="pages/incident_detail.html", context=ctx
    )


@router.post("/{incident_id}/update")
async def incident_update_submit(
    incident_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("incidents:manage"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Update incident status, severity, priority, assignment, resolution, and impacted resources."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    try:
        inc = incident_service.update_incident(
            db,
            incident_id,
            title=form.get_stripped("title") or None,
            description=form.get_stripped("description") or None,
            severity=form.get_stripped("severity") or None,
            priority=form.get_stripped("priority") or None,
            status=form.get_stripped("status") or None,
            assignee_id=form.get_int("assignee_id"),
            resolution_summary=form.get_optional("resolution_summary"),
            asset_ids=form.get_int_list("asset_ids"),
            service_ids=form.get_int_list("service_ids"),
            actor=auth.user,
            ip_address=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/incidents/{inc.id}?flash={quote(f'Incident {inc.reference} updated.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        return RedirectResponse(
            url=f"/incidents/{incident_id}?flash={quote(exc.message)}&flash_type=error",
            status_code=303,
        )


@router.post("/{incident_id}/comments")
async def incident_comment_submit(
    incident_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("incidents:comment"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Add a comment update to an incident timeline."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    try:
        incident_service.add_incident_comment(
            db,
            incident_id,
            body=form.get_stripped("body"),
            author=auth.user,
            ip_address=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/incidents/{incident_id}?flash={quote('Comment posted.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        return RedirectResponse(
            url=f"/incidents/{incident_id}?flash={quote(exc.message)}&flash_type=error",
            status_code=303,
        )


@router.post("/{incident_id}/delete")
async def incident_delete_submit(
    incident_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("incidents:manage"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Delete an incident."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    incident_service.delete_incident(db, incident_id, actor=auth.user, ip_address=auth.ip_address)
    return RedirectResponse(
        url=f"/incidents?flash={quote('Incident deleted.')}&flash_type=success",
        status_code=303,
    )
