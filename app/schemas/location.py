"""Pydantic schemas for physical locations."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LocationType = Literal["datacenter", "building", "room", "rack"]


class LocationBrief(BaseModel):
    """Compact location reference embedded in asset responses."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    location_type: str
    code: str | None = None


class LocationRead(BaseModel):
    """Full location API response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    location_type: str
    code: str | None
    parent_id: int | None
    address: str | None
    capacity_units: int | None
    description: str | None
    path: str | None = None
    asset_count: int = 0
    created_at: datetime
    updated_at: datetime


class LocationCreatePayload(BaseModel):
    """Payload for creating a location."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    location_type: LocationType
    code: str | None = Field(default=None, max_length=64)
    parent_id: int | None = None
    address: str | None = Field(default=None, max_length=255)
    capacity_units: int | None = Field(default=None, ge=1, le=10000)
    description: str | None = Field(default=None, max_length=4000)


class LocationUpdatePayload(BaseModel):
    """Payload for partially updating a location."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    location_type: LocationType | None = None
    code: str | None = Field(default=None, max_length=64)
    parent_id: int | None = None
    address: str | None = Field(default=None, max_length=255)
    capacity_units: int | None = Field(default=None, ge=1, le=10000)
    description: str | None = Field(default=None, max_length=4000)
