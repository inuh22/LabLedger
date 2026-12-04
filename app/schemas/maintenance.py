"""Pydantic schemas for scheduled maintenance windows."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.asset import AssetBrief
from app.schemas.common import UserBrief
from app.schemas.service import ServiceBrief

MaintenanceStatus = Literal["scheduled", "in_progress", "completed", "cancelled"]


class MaintenanceRead(BaseModel):
    """Full maintenance window API projection."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    reference: str
    title: str
    description: str | None
    status: str
    start_time: datetime
    end_time: datetime
    created_by_id: int | None
    created_by: UserBrief | None = None
    assigned_to_id: int | None
    assigned_to: UserBrief | None = None
    assets: list[AssetBrief] = Field(default_factory=list)
    services: list[ServiceBrief] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class MaintenanceCreatePayload(BaseModel):
    """Payload for scheduling a new maintenance window."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
    status: MaintenanceStatus = "scheduled"
    start_time: datetime
    end_time: datetime
    assigned_to_id: int | None = None
    asset_ids: list[int] = Field(default_factory=list)
    service_ids: list[int] = Field(default_factory=list)


class MaintenanceUpdatePayload(BaseModel):
    """Payload for partially updating a maintenance window."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
    status: MaintenanceStatus | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    assigned_to_id: int | None = None
    asset_ids: list[int] | None = None
    service_ids: list[int] | None = None
