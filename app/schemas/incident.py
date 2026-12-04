"""Pydantic schemas for incidents and incident comments."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.asset import AssetBrief
from app.schemas.common import UserBrief
from app.schemas.service import ServiceBrief

IncidentSeverity = Literal["critical", "high", "medium", "low"]
IncidentPriority = Literal["p1", "p2", "p3", "p4"]
IncidentStatus = Literal["open", "investigating", "identified", "monitoring", "resolved", "closed"]


class IncidentCommentRead(BaseModel):
    """Incident comment or automated status timeline item."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    incident_id: int
    author_id: int | None
    author: UserBrief | None = None
    comment_type: str
    body: str
    created_at: datetime


class IncidentRead(BaseModel):
    """Full incident API projection."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    reference: str
    title: str
    description: str
    severity: str
    priority: str
    status: str
    reporter_id: int | None
    reporter: UserBrief | None = None
    assignee_id: int | None
    assignee: UserBrief | None = None
    resolution_summary: str | None
    started_at: datetime
    resolved_at: datetime | None
    closed_at: datetime | None
    assets: list[AssetBrief] = Field(default_factory=list)
    services: list[ServiceBrief] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class IncidentDetailRead(IncidentRead):
    """Incident projection including chronological comments."""

    comments: list[IncidentCommentRead] = Field(default_factory=list)


class IncidentCreatePayload(BaseModel):
    """Payload for reporting a new incident."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=8000)
    severity: IncidentSeverity = "medium"
    priority: IncidentPriority = "p3"
    assignee_id: int | None = None
    asset_ids: list[int] = Field(default_factory=list)
    service_ids: list[int] = Field(default_factory=list)


class IncidentUpdatePayload(BaseModel):
    """Payload for managing incident assignment, severity, priority, status, and resolution."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=8000)
    severity: IncidentSeverity | None = None
    priority: IncidentPriority | None = None
    status: IncidentStatus | None = None
    assignee_id: int | None = None
    resolution_summary: str | None = Field(default=None, max_length=8000)
    asset_ids: list[int] | None = None
    service_ids: list[int] | None = None


class IncidentCommentCreatePayload(BaseModel):
    """Payload for adding a comment update to an incident."""

    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=4000)
