"""Pydantic schemas for infrastructure assets."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.location import LocationBrief

AssetType = Literal[
    "physical_server",
    "virtual_machine",
    "container",
    "router",
    "switch",
    "storage_device",
]
AssetStatus = Literal["active", "maintenance", "degraded", "offline", "decommissioned"]


class AssetBrief(BaseModel):
    """Compact asset projection embedded in service, incident, and maintenance responses."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    asset_type: str
    hostname: str
    ip_address: str | None
    status: str


class AssetRead(BaseModel):
    """Full infrastructure asset API response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    asset_tag: str | None
    asset_type: str
    hostname: str
    ip_address: str | None
    operating_system: str | None
    status: str
    location_id: int | None
    location: LocationBrief | None = None
    cpu_cores: int | None
    memory_gb: int | None
    storage_gb: int | None
    serial_number: str | None
    description: str | None
    created_at: datetime
    updated_at: datetime


class AssetCreatePayload(BaseModel):
    """Payload for registering an infrastructure asset."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    asset_type: AssetType
    hostname: str = Field(min_length=1, max_length=255)
    ip_address: str | None = Field(default=None, max_length=64)
    operating_system: str | None = Field(default=None, max_length=120)
    status: AssetStatus = "active"
    location_id: int | None = None
    asset_tag: str | None = Field(default=None, max_length=64)
    cpu_cores: int | None = Field(default=None, ge=0, le=4096)
    memory_gb: int | None = Field(default=None, ge=0, le=65536)
    storage_gb: int | None = Field(default=None, ge=0, le=10_000_000)
    serial_number: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=4000)


class AssetUpdatePayload(BaseModel):
    """Payload for partially updating an infrastructure asset."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    asset_type: AssetType | None = None
    hostname: str | None = Field(default=None, min_length=1, max_length=255)
    ip_address: str | None = Field(default=None, max_length=64)
    operating_system: str | None = Field(default=None, max_length=120)
    status: AssetStatus | None = None
    location_id: int | None = None
    asset_tag: str | None = Field(default=None, max_length=64)
    cpu_cores: int | None = Field(default=None, ge=0, le=4096)
    memory_gb: int | None = Field(default=None, ge=0, le=65536)
    storage_gb: int | None = Field(default=None, ge=0, le=10_000_000)
    serial_number: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
