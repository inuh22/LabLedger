"""Pydantic schemas for hosted applications and services."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.asset import AssetBrief
from app.schemas.common import UserBrief

ServiceEnvironment = Literal["production", "staging", "development", "testing", "lab"]
ServiceStatus = Literal["operational", "degraded", "outage", "maintenance", "retired"]


class ServiceBrief(BaseModel):
    """Compact service projection embedded in dependency, incident, and maintenance responses."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    environment: str
    status: str


class ServiceRead(BaseModel):
    """Full hosted service response including host assets and service dependencies."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    description: str | None
    environment: str
    url: str | None
    status: str
    owner_id: int | None
    owner: UserBrief | None = None
    assets: list[AssetBrief] = Field(default_factory=list)
    dependencies: list[ServiceBrief] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ServiceCreatePayload(BaseModel):
    """Payload for registering a hosted service."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    environment: ServiceEnvironment = "production"
    url: str | None = Field(default=None, max_length=255)
    status: ServiceStatus = "operational"
    owner_id: int | None = None
    asset_ids: list[int] = Field(default_factory=list)
    dependency_ids: list[int] = Field(default_factory=list)


class ServiceUpdatePayload(BaseModel):
    """Payload for partially updating a hosted service."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    environment: ServiceEnvironment | None = None
    url: str | None = Field(default=None, max_length=255)
    status: ServiceStatus | None = None
    owner_id: int | None = None
    asset_ids: list[int] | None = None
    dependency_ids: list[int] | None = None
