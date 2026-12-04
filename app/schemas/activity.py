"""Pydantic schemas for activity audit log entries."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ActivityLogRead(BaseModel):
    """Immutable audit log entry returned by the REST API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_id: int | None
    actor_username: str
    action: str
    resource_type: str
    resource_id: int | None
    resource_name: str | None
    summary: str
    details_json: str | None
    ip_address: str | None
    created_at: datetime
