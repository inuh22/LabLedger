"""HTML web routes for user authentication (login, registration, logout)."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings, templates
from app.core.exceptions import DomainError
from app.core.forms import parse_form_data
from app.database.session import get_db
from app.dependencies import (
    AuthContext,
    clear_session_cookie,
    get_client_ip,
    get_optional_auth,
    require_web_auth,
    set_session_cookie,
    verify_csrf,
)
from app.models.user import User
from app.services import auth_service, setting_service

router = APIRouter()


def _safe_next_url(raw: str | None) -> str:
    """Allow only safe relative internal redirect paths."""
    if not raw:
        return "/"
    candidate = raw.strip()
    if not candidate.startswith("/") or candidate.startswith("//") or "\\" in candidate:
        return "/"
    return candidate


@router.get("/login")
def login_page(
    request: Request,
    auth: Annotated[AuthContext | None, Depends(get_optional_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    """Render the login screen or redirect authenticated users to the dashboard."""
    if auth is not None:
        return RedirectResponse(url="/", status_code=303)
    app_settings = setting_service.get_settings_map(db)
    total_users = int(db.scalar(select(func.count(User.id))) or 0)
    return templates.TemplateResponse(
        request=request,
        name="pages/login.html",
        context={
            "site_name": app_settings.get("site_name", "LabLedger"),
            "organization_name": app_settings.get("organization_name", "Infrastructure Operations"),
            "allow_self_registration": total_users == 0 or bool(app_settings.get("allow_self_registration", True)),
            "next_url": _safe_next_url(request.query_params.get("next")),
            "flash": request.query_params.get("flash"),
            "flash_type": request.query_params.get("flash_type", "info"),
        },
    )


@router.post("/login")
async def login_submit(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Authenticate submitted credentials and issue a rotated session cookie."""
    form = await parse_form_data(request)
    identifier = form.get_stripped("identifier")
    password = form.get("password")
    next_url = _safe_next_url(form.get("next"))

    try:
        user = auth_service.authenticate_user(db, identifier=identifier, password=password)
        cookie_name = get_settings().SESSION_COOKIE_NAME
        prev_token = request.cookies.get(cookie_name)
        _, raw_token = auth_service.create_session(
            db,
            user,
            ip_address=get_client_ip(request),
            user_agent=request.headers.get("user-agent"),
            previous_raw_token=prev_token,
        )
        ttl_hours = int(setting_service.get_setting_value(db, "session_ttl_hours", 24) or 24)
        response = RedirectResponse(url=next_url, status_code=303)
        set_session_cookie(response, raw_token, ttl_hours=ttl_hours)
        return response
    except DomainError as exc:
        app_settings = setting_service.get_settings_map(db)
        total_users = int(db.scalar(select(func.count(User.id))) or 0)
        return templates.TemplateResponse(
            request=request,
            name="pages/login.html",
            context={
                "site_name": app_settings.get("site_name", "LabLedger"),
                "organization_name": app_settings.get("organization_name", "Infrastructure Operations"),
                "allow_self_registration": total_users == 0 or bool(app_settings.get("allow_self_registration", True)),
                "next_url": next_url,
                "identifier": identifier,
                "error": exc.message,
            },
            status_code=401,
        )


@router.get("/register")
def register_page(
    request: Request,
    auth: Annotated[AuthContext | None, Depends(get_optional_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    """Render the self-registration page when enabled (or for first-user bootstrap)."""
    if auth is not None:
        return RedirectResponse(url="/", status_code=303)
    total_users = int(db.scalar(select(func.count(User.id))) or 0)
    app_settings = setting_service.get_settings_map(db)
    if total_users > 0 and not bool(app_settings.get("allow_self_registration", True)):
        return RedirectResponse(
            url=f"/login?flash={quote('Self-registration is disabled by an administrator.')}&flash_type=warning",
            status_code=303,
        )
    return templates.TemplateResponse(
        request=request,
        name="pages/register.html",
        context={
            "site_name": app_settings.get("site_name", "LabLedger"),
            "organization_name": app_settings.get("organization_name", "Infrastructure Operations"),
            "is_first_user": total_users == 0,
            "min_password_length": get_settings().MIN_PASSWORD_LENGTH,
            "form_values": {},
        },
    )


@router.post("/register")
async def register_submit(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Process account registration and sign the newly registered user in."""
    form = await parse_form_data(request)
    values = {
        "full_name": form.get_stripped("full_name"),
        "username": form.get_stripped("username"),
        "email": form.get_stripped("email"),
    }
    password = form.get("password")

    try:
        user = auth_service.register_user(
            db,
            username=values["username"],
            email=values["email"],
            full_name=values["full_name"],
            password=password,
            ip_address=get_client_ip(request),
        )
        _, raw_token = auth_service.create_session(
            db,
            user,
            ip_address=get_client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
        ttl_hours = int(setting_service.get_setting_value(db, "session_ttl_hours", 24) or 24)
        response = RedirectResponse(
            url=f"/?flash={quote(f'Welcome to LabLedger, {user.full_name}!')}&flash_type=success",
            status_code=303,
        )
        set_session_cookie(response, raw_token, ttl_hours=ttl_hours)
        return response
    except DomainError as exc:
        total_users = int(db.scalar(select(func.count(User.id))) or 0)
        app_settings = setting_service.get_settings_map(db)
        return templates.TemplateResponse(
            request=request,
            name="pages/register.html",
            context={
                "site_name": app_settings.get("site_name", "LabLedger"),
                "organization_name": app_settings.get("organization_name", "Infrastructure Operations"),
                "is_first_user": total_users == 0,
                "min_password_length": get_settings().MIN_PASSWORD_LENGTH,
                "form_values": values,
                "error": exc.message,
            },
            status_code=exc.status_code,
        )


@router.post("/logout")
async def logout_submit(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_web_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    """Revoke the user's server-side session and redirect to /login."""
    form = await parse_form_data(request)
    verify_csrf(request, auth, form)
    cookie_name = get_settings().SESSION_COOKIE_NAME
    raw_token = request.cookies.get(cookie_name)
    auth_service.revoke_session(db, raw_token, actor=auth.user, ip_address=auth.ip_address)
    response = RedirectResponse(
        url=f"/login?flash={quote('You have been signed out.')}&flash_type=info",
        status_code=303,
    )
    clear_session_cookie(response)
    return response
