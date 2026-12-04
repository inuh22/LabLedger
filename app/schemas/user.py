"""Pydantic schemas for user management and personal preferences."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class UserRead(BaseModel):
    """Public user projection (never exposes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: str
    full_name: str
    role: str
    is_active: bool
    last_login_at: datetime | None
    pref_theme: str
    pref_timezone: str
    pref_page_size: int
    created_at: datetime
    updated_at: datetime


class UserCreatePayload(BaseModel):
    """Admin payload for creating a new user account."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=64)
    email: str = Field(min_length=5, max_length=255)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=256)
    role: Literal["admin", "operator", "viewer"] = "viewer"
    is_active: bool = True


class UserUpdatePayload(BaseModel):
    """Admin payload for updating an existing user account."""

    model_config = ConfigDict(extra="forbid")

    email: str | None = Field(default=None, min_length=5, max_length=255)
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    role: Literal["admin", "operator", "viewer"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=256)


class PreferencesUpdatePayload(BaseModel):
    """Self-service payload for updating user preferences or changing own password."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    pref_theme: Literal["dark", "light"] | None = None
    pref_timezone: str | None = Field(default=None, min_length=1, max_length=64)
    pref_page_size: int | None = Field(default=None, ge=10, le=100)
    current_password: str | None = Field(default=None, min_length=1, max_length=256)
    new_password: str | None = Field(default=None, min_length=8, max_length=256)
