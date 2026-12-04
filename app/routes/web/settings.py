"""HTML web routes for user preferences, personal API tokens, and global settings."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import templates
from app.core.exceptions import DomainError
from app.core.forms import parse_form_data
from app.database.session import get_db
from app.dependencies import (
    AuthContext,
    build_base_context,
    require_web_auth,
    require_web_permission,
    verify_csrf,
)
from app.services import auth_service, setting_service, user_service

router = APIRouter(prefix="/settings")


def _render_settings(
    request: Request,
    db: Session,
    auth: AuthContext,
    *,
    extra: dict | None = None,
    status_code: int = 200,
):
    """Render the unified settings view with preferences, API tokens, and admin config."""
    payload = {
        "api_tokens": auth_service.list_api_tokens(db, auth.user.id),
        "setting_rows": setting_service.list_settings(db),
    }
    if extra:
        payload.update(extra)
    ctx = build_base_context(
        request,
        db,
        auth,
        active_nav="settings",
        page_title="Settings & Preferences",
        extra=payload,
    )
    return templates.TemplateResponse(
        request=request, name="pages/settings.html", context=ctx, status_code=status_code
    )


@router.get("")
def settings_page(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    """Display personal preferences, API tokens, and global settings."""
    return _render_settings(request, db, auth)


@router.post("/preferences")
async def update_preferences_submit(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    """Save the current user's preferences or change their password."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    try:
        user_service.update_user_preferences(
            db,
            auth.user,
            full_name=form.get_stripped("full_name"),
            pref_theme=form.get_stripped("pref_theme"),
            pref_timezone=form.get_stripped("pref_timezone"),
            pref_page_size=form.get_int("pref_page_size"),
            current_password=form.get("current_password") or None,
            new_password=form.get("new_password") or None,
            ip_address=auth.ip_address,
        )
        return RedirectResponse(
            url=f"/settings?flash={quote('Preferences saved.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        return _render_settings(
            request, db, auth, extra={"pref_error": exc.message}, status_code=exc.status_code
        )


@router.post("/tokens")
async def create_api_token_submit(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    """Generate a new personal API bearer token and display it once."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    try:
        _, raw_token = auth_service.create_api_token(
            db,
            auth.user,
            name=form.get_stripped("name"),
            expires_days=form.get_int("expires_days"),
            ip_address=auth.ip_address,
        )
        return _render_settings(
            request,
            db,
            auth,
            extra={
                "new_api_token": raw_token,
                "flash": "Personal API token generated.",
                "flash_type": "success",
            },
            status_code=201,
        )
    except DomainError as exc:
        return _render_settings(
            request, db, auth, extra={"token_error": exc.message}, status_code=exc.status_code
        )


@router.post("/tokens/{token_id}/revoke")
async def revoke_api_token_submit(
    token_id: int,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    """Revoke a personal API token."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    try:
        auth_service.revoke_api_token(db, token_id, user=auth.user, ip_address=auth.ip_address)
        return RedirectResponse(
            url=f"/settings?flash={quote('API token revoked.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        return RedirectResponse(
            url=f"/settings?flash={quote(exc.message)}&flash_type=error",
            status_code=303,
        )


@router.post("/application")
async def update_application_settings_submit(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_permission("settings:manage"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Save global application settings (Administrator only)."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    updates = {
        spec["key"]: form.get(spec["key"])
        for spec in setting_service.DEFAULT_SETTINGS
        if form.get(spec["key"]) != "" or spec["value_type"] == "str"
    }
    try:
        setting_service.update_settings(
            db, updates, actor=auth.user, ip_address=auth.ip_address
        )
        return RedirectResponse(
            url=f"/settings?flash={quote('Application settings updated.')}&flash_type=success",
            status_code=303,
        )
    except DomainError as exc:
        return _render_settings(
            request, db, auth, extra={"app_error": exc.message}, status_code=exc.status_code
        )
