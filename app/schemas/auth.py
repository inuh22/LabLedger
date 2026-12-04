"""Pydantic schemas for authentication and personal API token endpoints."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RegisterPayload(BaseModel):
    """Payload for new user registration."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=64)
    email: str = Field(min_length=5, max_length=255)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=256)


class LoginPayload(BaseModel):
    """Payload for session/token authentication."""

    model_config = ConfigDict(extra="forbid")

    identifier: str = Field(min_length=1, max_length=255, description="Username or email address")
    password: str = Field(min_length=1, max_length=256)
    issue_api_token: bool = Field(
        default=False,
        description="When true, also mint a personal API bearer token returned once.",
    )
    token_name: str | None = Field(default=None, max_length=100)


class ApiTokenCreatePayload(BaseModel):
    """Payload for minting a personal API bearer token."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    expires_days: int | None = Field(default=90, ge=1, le=365)


class ApiTokenRead(BaseModel):
    """Public metadata for an active personal API token (never exposes hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    token_prefix: str
    last_used_at: datetime | None
    expires_at: datetime | None
    created_at: datetime


class ApiTokenCreated(ApiTokenRead):
    """One-time response including the plaintext bearer token."""

    token: str
