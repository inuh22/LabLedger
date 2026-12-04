"""REST API user management endpoints (Administrator only)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.dependencies import AuthContext, require_api_permission
from app.schemas.common import MessageResponse, PaginatedResponse
from app.schemas.user import UserCreatePayload, UserRead, UserUpdatePayload
from app.services import user_service

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=PaginatedResponse[UserRead])
def api_list_users(
    _auth: Annotated[AuthContext, Depends(require_api_permission("users:read"))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    role: str | None = None,
    is_active: bool | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> PaginatedResponse[UserRead]:
    """List users with optional search, role, active-state filters, and pagination."""
    result = user_service.list_users(
        db, q=q, role=role, is_active=is_active, page=page, page_size=page_size
    )
    return PaginatedResponse[UserRead](
        items=[UserRead.model_validate(u) for u in result["items"]],
        total=result["total"],
        page=result["page"],
        page_size=result["page_size"],
        total_pages=result["total_pages"],
    )


@router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def api_create_user(
    payload: UserCreatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("users:manage"))],
    db: Annotated[Session, Depends(get_db)],
) -> UserRead:
    """Create a new user account with the specified role."""
    user = user_service.create_user(
        db,
        username=payload.username,
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
        role=payload.role,
        is_active=payload.is_active,
        actor=auth.user,
        ip_address=auth.ip_address,
    )
    return UserRead.model_validate(user)


@router.get("/{user_id}", response_model=UserRead)
def api_get_user(
    user_id: int,
    _auth: Annotated[AuthContext, Depends(require_api_permission("users:read"))],
    db: Annotated[Session, Depends(get_db)],
) -> UserRead:
    """Fetch a single user record by ID."""
    return UserRead.model_validate(user_service.get_user_by_id(db, user_id))


@router.patch("/{user_id}", response_model=UserRead)
def api_update_user(
    user_id: int,
    payload: UserUpdatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("users:manage"))],
    db: Annotated[Session, Depends(get_db)],
) -> UserRead:
    """Update a user's profile, role, active status, or password."""
    user = user_service.update_user(
        db,
        user_id,
        full_name=payload.full_name,
        email=payload.email,
        role=payload.role,
        is_active=payload.is_active,
        password=payload.password,
        actor=auth.user,
        ip_address=auth.ip_address,
    )
    return UserRead.model_validate(user)


@router.delete("/{user_id}", response_model=MessageResponse)
def api_delete_user(
    user_id: int,
    auth: Annotated[AuthContext, Depends(require_api_permission("users:manage"))],
    db: Annotated[Session, Depends(get_db)],
) -> MessageResponse:
    """Delete a user account (protected against self-deletion and last-admin loss)."""
    user_service.delete_user(db, user_id, actor=auth.user, ip_address=auth.ip_address)
    return MessageResponse(message=f"User #{user_id} deleted.")
