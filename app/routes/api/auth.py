"""REST API authentication, session, and personal API token endpoints."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.session import get_db
from app.dependencies import (
    AuthContext,
    clear_session_cookie,
    get_client_ip,
    require_api_auth,
    set_session_cookie,
)
from app.schemas.auth import (
    ApiTokenCreated,
    ApiTokenCreatePayload,
    ApiTokenRead,
    LoginPayload,
    RegisterPayload,
)
from app.schemas.common import MessageResponse
from app.schemas.user import UserRead
from app.services import auth_service
from app.services.setting_service import get_setting_value

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def api_register(
    payload: RegisterPayload,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> UserRead:
    """Register a new user account."""
    user = auth_service.register_user(
        db,
        username=payload.username,
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
        ip_address=get_client_ip(request),
    )
    return UserRead.model_validate(user)


@router.post("/login")
def api_login(
    payload: LoginPayload,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Authenticate credentials, set a rotated session cookie, and optionally mint a Bearer token."""
    user = auth_service.authenticate_user(
        db,
        identifier=payload.identifier,
        password=payload.password,
    )
    cookie_name = get_settings().SESSION_COOKIE_NAME
    prev_token = request.cookies.get(cookie_name)
    session_obj, raw_session_token = auth_service.create_session(
        db,
        user,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("user-agent"),
        previous_raw_token=prev_token,
    )
    ttl_hours = int(get_setting_value(db, "session_ttl_hours", 24) or 24)
    set_session_cookie(response, raw_session_token, ttl_hours=ttl_hours)

    result: dict[str, Any] = {
        "user": UserRead.model_validate(user).model_dump(mode="json"),
        "csrf_token": session_obj.csrf_token,
    }
    if payload.issue_api_token:
        token_name = payload.token_name or "API Login Token"
        token_row, raw_api_token = auth_service.create_api_token(
            db,
            user,
            name=token_name,
            expires_days=90,
            ip_address=get_client_ip(request),
        )
        result["api_token"] = raw_api_token
        result["api_token_id"] = token_row.id

    return result


@router.post("/logout", response_model=MessageResponse)
def api_logout(
    request: Request,
    response: Response,
    auth: Annotated[AuthContext, Depends(require_api_auth)],
    db: Annotated[Session, Depends(get_db)],
) -> MessageResponse:
    """Revoke the active session and clear the session cookie."""
    cookie_name = get_settings().SESSION_COOKIE_NAME
    raw_token = request.cookies.get(cookie_name)
    auth_service.revoke_session(db, raw_token, actor=auth.user, ip_address=auth.ip_address)
    clear_session_cookie(response)
    return MessageResponse(message="Signed out successfully.")


@router.get("/me", response_model=UserRead)
def api_me(auth: Annotated[AuthContext, Depends(require_api_auth)]) -> UserRead:
    """Return the currently authenticated user profile."""
    return UserRead.model_validate(auth.user)


@router.get("/tokens", response_model=list[ApiTokenRead])
def api_list_tokens(
    auth: Annotated[AuthContext, Depends(require_api_auth)],
    db: Annotated[Session, Depends(get_db)],
) -> list[ApiTokenRead]:
    """List active personal API tokens for the authenticated user."""
    tokens = auth_service.list_api_tokens(db, auth.user.id)
    return [ApiTokenRead.model_validate(t) for t in tokens]


@router.post("/tokens", response_model=ApiTokenCreated, status_code=status.HTTP_201_CREATED)
def api_create_token(
    payload: ApiTokenCreatePayload,
    auth: Annotated[AuthContext, Depends(require_api_auth)],
    db: Annotated[Session, Depends(get_db)],
) -> ApiTokenCreated:
    """Mint a new personal API bearer token (plaintext returned once)."""
    token_row, raw_token = auth_service.create_api_token(
        db,
        auth.user,
        name=payload.name,
        expires_days=payload.expires_days,
        ip_address=auth.ip_address,
    )
    data = ApiTokenRead.model_validate(token_row).model_dump()
    return ApiTokenCreated(**data, token=raw_token)


@router.delete("/tokens/{token_id}", response_model=MessageResponse)
def api_revoke_token(
    token_id: int,
    auth: Annotated[AuthContext, Depends(require_api_auth)],
    db: Annotated[Session, Depends(get_db)],
) -> MessageResponse:
    """Revoke a personal API token."""
    auth_service.revoke_api_token(db, token_id, user=auth.user, ip_address=auth.ip_address)
    return MessageResponse(message="API token revoked.")
