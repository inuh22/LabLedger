"""FastAPI dependencies for authentication, authorization, CSRF, and template context."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.forms import FormData
from app.core.permissions import has_permission
from app.core.security import constant_time_equals
from app.database.session import get_db
from app.models.incident import Incident
from app.models.session import UserSession
from app.models.user import User
from app.services.auth_service import resolve_api_token, resolve_session
from app.services.setting_service import get_settings_map


class WebRedirectRequired(Exception):
    """Internal signal to redirect unauthenticated web requests to /login."""

    def __init__(self, location: str) -> None:
        self.location = location


@dataclass(slots=True)
class AuthContext:
    """Resolved authenticated caller, optional session, and request metadata."""

    user: User
    session: UserSession | None
    auth_method: str  # "session" | "bearer"
    ip_address: str | None


def get_client_ip(request: Request) -> str | None:
    """Extract a best-effort client IP address from the incoming request."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    if request.client and request.client.host:
        return str(request.client.host)[:64]
    return None


def set_session_cookie(response: Response, raw_token: str, *, ttl_hours: int = 24) -> None:
    """Attach the hardened session cookie to a response."""
    settings = get_settings()
    response.set_cookie(
        key=settings.SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.APP_ENV == "production",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    """Remove the session cookie from the browser."""
    settings = get_settings()
    response.delete_cookie(
        key=settings.SESSION_COOKIE_NAME,
        httponly=True,
        samesite="lax",
        secure=settings.APP_ENV == "production",
        path="/",
    )


def get_optional_auth(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> AuthContext | None:
    """Resolve the current user from Bearer token (on API) or session cookie."""
    ip_address = get_client_ip(request)
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        raw_bearer = auth_header[7:].strip()
        user = resolve_api_token(db, raw_bearer)
        if user is not None:
            return AuthContext(user=user, session=None, auth_method="bearer", ip_address=ip_address)
        return None

    cookie_name = get_settings().SESSION_COOKIE_NAME
    raw_cookie = request.cookies.get(cookie_name)
    resolved = resolve_session(db, raw_cookie)
    if resolved is None:
        return None
    session_obj, user = resolved
    return AuthContext(user=user, session=session_obj, auth_method="session", ip_address=ip_address)


def require_api_auth(
    auth: Annotated[AuthContext | None, Depends(get_optional_auth)],
) -> AuthContext:
    """Require authentication for JSON API routes (returns 401 on failure)."""
    if auth is None:
        raise AuthenticationError("Authentication required.")
    return auth


def require_web_auth(
    request: Request,
    auth: Annotated[AuthContext | None, Depends(get_optional_auth)],
) -> AuthContext:
    """Require authentication for HTML/HTMX routes (redirects to /login on failure)."""
    if auth is None:
        next_target = request.url.path
        if request.url.query:
            next_target = f"{next_target}?{request.url.query}"
        raise WebRedirectRequired(f"/login?next={quote(next_target, safe='/')}")
    return auth


def require_api_permission(permission: str):
    """Dependency factory enforcing an RBAC permission on JSON API routes."""

    def _dependency(auth: Annotated[AuthContext, Depends(require_api_auth)]) -> AuthContext:
        if not has_permission(auth.user.role, permission):
            raise AuthorizationError(f"Permission '{permission}' is required.")
        return auth

    return _dependency


def require_web_permission(permission: str):
    """Dependency factory enforcing an RBAC permission on web routes."""

    def _dependency(auth: Annotated[AuthContext, Depends(require_web_auth)]) -> AuthContext:
        if not has_permission(auth.user.role, permission):
            raise AuthorizationError(f"Permission '{permission}' is required.")
        return auth

    return _dependency


def verify_csrf(request: Request, auth: AuthContext, form: FormData | None = None) -> None:
    """Verify the per-session synchronizer CSRF token on web state-changing requests."""
    if auth.auth_method != "session" or auth.session is None:
        return
    submitted = request.headers.get("x-csrf-token")
    if not submitted and form is not None:
        submitted = form.get("csrf_token")
    if not constant_time_equals(submitted, auth.session.csrf_token):
        raise HTTPException(status_code=403, detail="Invalid or missing CSRF token.")


def build_base_context(
    request: Request,
    db: Session,
    auth: AuthContext | None,
    *,
    active_nav: str = "dashboard",
    page_title: str = "LabLedger",
    flash: str | None = None,
    flash_type: str = "success",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build standard Jinja2 context shared across all authenticated web pages."""
    app_settings = get_settings_map(db)
    open_incidents_count = 0
    if auth is not None:
        open_incidents_count = int(
            db.scalar(
                select(func.count(Incident.id)).where(
                    Incident.status.notin_(["resolved", "closed"])
                )
            )
            or 0
        )

    msg = flash or request.query_params.get("flash")
    msg_type = flash_type if flash else request.query_params.get("flash_type", "success")
    if msg_type not in {"success", "error", "warning", "info"}:
        msg_type = "info"

    ctx: dict[str, Any] = {
        "active_nav": active_nav,
        "page_title": page_title,
        "current_user": auth.user if auth else None,
        "csrf_token": auth.session.csrf_token if (auth and auth.session) else "",
        "app_settings": app_settings,
        "site_name": app_settings.get("site_name", "LabLedger"),
        "organization_name": app_settings.get("organization_name", "Infrastructure Operations"),
        "user_theme": auth.user.pref_theme if auth else "dark",
        "user_tz": auth.user.pref_timezone if auth else app_settings.get("default_timezone", "UTC"),
        "open_incidents_count": open_incidents_count,
        "flash": msg,
        "flash_type": msg_type,
        "can": lambda perm: (has_permission(auth.user.role, perm) if auth else False),
    }
    if extra:
        ctx.update(extra)
    return ctx
