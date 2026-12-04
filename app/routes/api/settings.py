"""REST API endpoints for global application settings and personal preferences."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.dependencies import AuthContext, require_api_auth, require_api_permission
from app.schemas.setting import AppSettingRead, AppSettingsUpdatePayload
from app.schemas.user import PreferencesUpdatePayload, UserRead
from app.services import setting_service, user_service

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=list[AppSettingRead])
def api_get_settings(
    _auth: Annotated[AuthContext, Depends(require_api_auth)],
    db: Annotated[Session, Depends(get_db)],
) -> list[AppSettingRead]:
    """Return persistent application settings."""
    rows = setting_service.list_settings(db)
    return [AppSettingRead.model_validate(row) for row in rows]


@router.patch("", response_model=list[AppSettingRead])
def api_update_settings(
    payload: AppSettingsUpdatePayload,
    auth: Annotated[AuthContext, Depends(require_api_permission("settings:manage"))],
    db: Annotated[Session, Depends(get_db)],
) -> list[AppSettingRead]:
    """Update one or more global application settings (Administrator only)."""
    rows = setting_service.update_settings(
        db,
        payload.settings,
        actor=auth.user,
        ip_address=auth.ip_address,
    )
    return [AppSettingRead.model_validate(row) for row in rows]


@router.get("/preferences", response_model=UserRead)
def api_get_preferences(
    auth: Annotated[AuthContext, Depends(require_api_auth)],
) -> UserRead:
    """Return the authenticated user's profile and preferences."""
    return UserRead.model_validate(auth.user)


@router.patch("/preferences", response_model=UserRead)
def api_update_preferences(
    payload: PreferencesUpdatePayload,
    auth: Annotated[AuthContext, Depends(require_api_auth)],
    db: Annotated[Session, Depends(get_db)],
) -> UserRead:
    """Update the authenticated user's preferences or change their password."""
    updated = user_service.update_user_preferences(
        db,
        auth.user,
        full_name=payload.full_name,
        pref_theme=payload.pref_theme,
        pref_timezone=payload.pref_timezone,
        pref_page_size=payload.pref_page_size,
        current_password=payload.current_password,
        new_password=payload.new_password,
        ip_address=auth.ip_address,
    )
    return UserRead.model_validate(updated)
