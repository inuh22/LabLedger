"""Pydantic response schema for the operational dashboard API endpoint."""

from __future__ import annotations

from pydantic import BaseModel

from app.schemas.activity import ActivityLogRead
from app.schemas.incident import IncidentRead
from app.schemas.maintenance import MaintenanceRead


class DashboardOverviewRead(BaseModel):
    """Live aggregated operational statistics for LabLedger."""

    total_assets: int
    active_assets: int
    assets_by_type: dict[str, int]
    assets_by_status: dict[str, int]
    total_locations: int
    total_services: int
    services_by_status: dict[str, int]
    total_incidents: int
    open_incidents: int
    incidents_by_severity: dict[str, int]
    open_incidents_by_severity: dict[str, int]
    recent_open_incidents: list[IncidentRead]
    upcoming_maintenance_count: int
    upcoming_maintenance: list[MaintenanceRead]
    recent_activities: list[ActivityLogRead]
