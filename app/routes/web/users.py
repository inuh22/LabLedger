"""HTML web routes for user and role management (Administrator only)."""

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
from app.dependencies import AuthContext, build_base_context, require_web_permission, verify_csrf
from app.services import user_service

router = APIRouter(prefix="/users")


@router.get("")
def users_index(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("users:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    role: str | None = None,
    page: int = Query(default=1, ge=1),
):
    """Render the users and roles management page."""
    result = user_service.list_users(
        db, q=q, role=role, page=page, page_size=auth.user.pref_page_size
    )
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="users",
        page_title="Users & Roles",
        extra={
            "users": result["items"],
            "pagination": result,
            "filters": {"q": q or "", "role": role or ""},
            "form_values": {},
            "show_create": request.query_params.get("create") == "1",
        },
    )
    return templates.TemplateResponse(request=request, name="pages/users.html", context=ctx)


@router.post("")
async def users_create(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("users:manage"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Handle user creation form submission."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    values = {
        "full_name": form.get_stripped("full_name"),
        "username": form.get_stripped("username"),
        "email": form.get_stripped("email"),
        "role": form.get_stripped("role") or "viewer",
    }
    try:
        created = user_service.create_user(
            db,
            username=values["username"],
            email=values["email"],
            full_name=values["full_name"],
            password=form.get("password"),
            role=values["role"],
            is_active=form.get_bool("is_active"),
            actor=auth.user,
            ip_address=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/users?flash={quote(f'User @{created.username} created.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        result = user_service.list_users(db, page=1, page_size=auth.user.pref_page_size)
        ctx = build_base_context(
            request,
            db,
            auth,
            active_nav="users",
            page_title="Users & Roles",
            extra={
                "users": result["items"],
                "pagination": result,
                "filters": {"q": "", "role": ""},
                "form_values": values,
                "form_error": exc.message,
                "show_create": True,
            },
        )
        return templates.TemplateResponse(
            request=request, name="pages/users.html", context=ctx, status_code=exc.status_code
        )


@router.get("/{user_id}/edit")
def users_edit_page(
    user_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("users:manage"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Render the edit user form."""
    target = user_service.get_user_by_id(db, user_id)
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="users",
        page_title=f"Edit User @{target.username}",
        extra={"edit_user": target},
    )
    return templates.TemplateResponse(request=request, name="pages/user_edit.html", context=ctx)


@router.post("/{user_id}/edit")
async def users_edit_submit(
    user_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("users:manage"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Apply user role/profile/password updates."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    try:
        updated = user_service.update_user(
            db,
            user_id,
            full_name=form.get_stripped("full_name"),
            email=form.get_stripped("email"),
            role=form.get_stripped("role"),
            is_active=form.get_bool("is_active"),
            password=form.get("password") or None,
            actor=auth.user,
            ip_address=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/users?flash={quote(f'Updated user @{updated.username}.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        target = user_service.get_user_by_id(db, user_id)
        ctx = build_base_context(
            request,
            db,
            auth,
            active_nav="users",
            page_title=f"Edit User @{target.username}",
            extra={"edit_user": target, "form_error": exc.message},
        )
        return templates.TemplateResponse(
            request=request, name="pages/user_edit.html", context=ctx, status_code=exc.status_code
        )


@router.post("/{user_id}/delete")
async def users_delete_submit(
    user_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("users:manage"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Delete a user account and redirect back to the users table."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    try:
        user_service.delete_user(db, user_id, actor=auth.user, ip_address=auth.ip_address)
        return RedirectResponse(
            url=f"/users?flash={quote('User deleted.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        return RedirectResponse(
            url=f"/users?flash={quote(exc.message)}&flash_type=error",
            status_code=303,
        )
