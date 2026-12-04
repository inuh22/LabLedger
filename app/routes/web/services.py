"""HTML web routes for managing hosted applications and services."""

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
from app.services import asset_service, service_catalog_service, user_service

router = APIRouter(prefix="/services")


@router.get("")
def services_index(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("services:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    environment: str | None = None,
    status: str | None = None,
    page: int = Query(default=1, ge=1),
):
    """Render the hosted services catalog page."""
    result = service_catalog_service.list_services(
        db,
        q=q,
        environment=environment,
        status=status,
        page=page,
        page_size=auth.user.pref_page_size,
    )
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="services",
        page_title="Hosted Services",
        extra={
            "services": result["items"],
            "pagination": result,
            "all_assets": asset_service.list_all_assets(db),
            "all_services": service_catalog_service.list_all_services(db),
            "operators": user_service.list_assignable_operators(db),
            "environments": service_catalog_service.SERVICE_ENVIRONMENTS,
            "statuses": service_catalog_service.SERVICE_STATUSES,
            "filters": {"q": q or "", "environment": environment or "", "status": status or ""},
            "form_values": {},
            "show_create": request.query_params.get("create") == "1",
        },
    )
    return templates.TemplateResponse(request=request, name="pages/services.html", context=ctx)


@router.post("")
async def services_create(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("services:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Create a new hosted service linked to assets and upstream dependencies."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    values = {
        "name": form.get_stripped("name"),
        "environment": form.get_stripped("environment") or "production",
        "status": form.get_stripped("status") or "operational",
        "url": form.get_optional("url"),
        "owner_id": form.get_int("owner_id"),
        "description": form.get_optional("description"),
        "asset_ids": form.get_int_list("asset_ids"),
        "dependency_ids": form.get_int_list("dependency_ids"),
    }
    try:
        svc = service_catalog_service.create_service(
            db,
            **values,
            actor=auth.user,
            ip_address=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/services/{svc.id}?flash={quote(f'Service {svc.name} created.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        result = service_catalog_service.list_services(db, page=1, page_size=auth.user.pref_page_size)
        ctx = build_base_context(
            request,
            db,
            auth,
            active_nav="services",
            page_title="Hosted Services",
            extra={
                "services": result["items"],
                "pagination": result,
                "all_assets": asset_service.list_all_assets(db),
                "all_services": service_catalog_service.list_all_services(db),
                "operators": user_service.list_assignable_operators(db),
                "environments": service_catalog_service.SERVICE_ENVIRONMENTS,
                "statuses": service_catalog_service.SERVICE_STATUSES,
                "filters": {"q": "", "environment": "", "status": ""},
                "form_values": values,
                "form_error": exc.message,
                "show_create": True,
            },
        )
        return templates.TemplateResponse(
            request=request, name="pages/services.html", context=ctx, status_code=exc.status_code
        )


@router.get("/{service_id}")
def service_detail(
    service_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("services:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Display hosted service details, host assets, dependencies, dependents, and incidents."""
    svc = service_catalog_service.get_service_by_id(db, service_id)
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="services",
        page_title=svc.name,
        extra={"service": svc},
    )
    return templates.TemplateResponse(request=request, name="pages/service_detail.html", context=ctx)


@router.get("/{service_id}/edit")
def service_edit_page(
    service_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("services:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Render the edit form for a hosted service."""
    svc = service_catalog_service.get_service_by_id(db, service_id)
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="services",
        page_title=f"Edit {svc.name}",
        extra={
            "service": svc,
            "selected_asset_ids": {a.id for a in svc.assets},
            "selected_dep_ids": {d.id for d in svc.dependencies},
            "all_assets": asset_service.list_all_assets(db),
            "all_services": [s for s in service_catalog_service.list_all_services(db) if s.id != svc.id],
            "operators": user_service.list_assignable_operators(db),
            "environments": service_catalog_service.SERVICE_ENVIRONMENTS,
            "statuses": service_catalog_service.SERVICE_STATUSES,
        },
    )
    return templates.TemplateResponse(request=request, name="pages/service_edit.html", context=ctx)


@router.post("/{service_id}/edit")
async def service_edit_submit(
    service_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("services:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Apply updates to a hosted service."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    try:
        svc = service_catalog_service.update_service(
            db,
            service_id,
            name=form.get_stripped("name"),
            environment=form.get_stripped("environment"),
            status=form.get_stripped("status"),
            url=form.get_optional("url"),
            owner_id=form.get_int("owner_id"),
            description=form.get_optional("description"),
            asset_ids=form.get_int_list("asset_ids"),
            dependency_ids=form.get_int_list("dependency_ids"),
            actor=auth.user,
            ip_address=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/services/{svc.id}?flash={quote('Service updated.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        svc = service_catalog_service.get_service_by_id(db, service_id)
        ctx = build_base_context(
            request,
            db,
            auth,
            active_nav="services",
            page_title=f"Edit {svc.name}",
            extra={
                "service": svc,
                "selected_asset_ids": set(form.get_int_list("asset_ids")),
                "selected_dep_ids": set(form.get_int_list("dependency_ids")),
                "all_assets": asset_service.list_all_assets(db),
                "all_services": [s for s in service_catalog_service.list_all_services(db) if s.id != svc.id],
                "operators": user_service.list_assignable_operators(db),
                "environments": service_catalog_service.SERVICE_ENVIRONMENTS,
                "statuses": service_catalog_service.SERVICE_STATUSES,
                "form_error": exc.message,
            },
        )
        return templates.TemplateResponse(
            request=request, name="pages/service_edit.html", context=ctx, status_code=exc.status_code
        )


@router.post("/{service_id}/delete")
async def service_delete_submit(
    service_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("services:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Delete a hosted service."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    service_catalog_service.delete_service(db, service_id, actor=auth.user, ip_address=auth.ip_address)
    return RedirectResponse(
        url=f"/services?flash={quote('Service deleted.')}&flash_type=success",
        status_code=303,
    )
