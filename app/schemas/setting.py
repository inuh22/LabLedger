"""Pydantic schemas for application settings endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class AppSettingRead(BaseModel):
    """Individual persistent application setting item."""

    model_config = ConfigDict(from_attributes=True)

    key: str
    value: str
    value_type: str
    category: str
    label: str
    description: str | None
    updated_at: datetime


class AppSettingsUpdatePayload(BaseModel):
    """Admin payload for batch updating application settings."""

    model_config = ConfigDict(extra="forbid")

    settings: dict[str, Any]
