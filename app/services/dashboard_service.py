"""Operational dashboard aggregation service backed entirely by live database queries."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.asset import Asset
from app.models.incident import Incident
from app.models.location import Location
from app.models.maintenance import MaintenanceWindow
from app.models.service import Service
from app.services.activity_service import list_recent_activities
from app.services.asset_service import ASSET_STATUSES, ASSET_TYPES
from app.services.incident_service import INCIDENT_SEVERITIES, OPEN_STATUSES
from app.services.maintenance_service import ACTIVE_CONFLICT_STATUSES, list_upcoming_maintenance
from app.services.service_catalog_service import SERVICE_STATUSES


def get_dashboard_overview(db: Session) -> dict[str, Any]:
    """Compute real-time infrastructure, service, incident, maintenance, and activity statistics."""
    total_assets = int(db.scalar(select(func.count(Asset.id))) or 0)
    total_locations = int(db.scalar(select(func.count(Location.id))) or 0)
    total_services = int(db.scalar(select(func.count(Service.id))) or 0)
    total_incidents = int(db.scalar(select(func.count(Incident.id))) or 0)

    # Assets grouped by type
    raw_by_type = dict(
        db.execute(select(Asset.asset_type, func.count(Asset.id)).group_by(Asset.asset_type)).all()
    )
    assets_by_type = {t: int(raw_by_type.get(t, 0)) for t in ASSET_TYPES}

    # Assets grouped by status
    raw_by_status = dict(
        db.execute(select(Asset.status, func.count(Asset.id)).group_by(Asset.status)).all()
    )
    assets_by_status = {s: int(raw_by_status.get(s, 0)) for s in ASSET_STATUSES}

    # Services grouped by status
    raw_svc_status = dict(
        db.execute(select(Service.status, func.count(Service.id)).group_by(Service.status)).all()
    )
    services_by_status = {s: int(raw_svc_status.get(s, 0)) for s in SERVICE_STATUSES}

    # Open incidents & severity groupings
    open_incidents_count = int(
        db.scalar(select(func.count(Incident.id)).where(Incident.status.in_(OPEN_STATUSES))) or 0
    )

    raw_all_sev = dict(
        db.execute(select(Incident.severity, func.count(Incident.id)).group_by(Incident.severity)).all()
    )
    incidents_by_severity = {sev: int(raw_all_sev.get(sev, 0)) for sev in INCIDENT_SEVERITIES}

    raw_open_sev = dict(
        db.execute(
            select(Incident.severity, func.count(Incident.id))
            .where(Incident.status.in_(OPEN_STATUSES))
            .group_by(Incident.severity)
        ).all()
    )
    open_incidents_by_severity = {sev: int(raw_open_sev.get(sev, 0)) for sev in INCIDENT_SEVERITIES}

    recent_open_incidents = list(
        db.scalars(
            select(Incident)
            .options(selectinload(Incident.assignee))
            .where(Incident.status.in_(OPEN_STATUSES))
            .order_by(Incident.created_at.desc())
            .limit(6)
        )
    )

    now = datetime.now(UTC)
    upcoming_maintenance_count = int(
        db.scalar(
            select(func.count(MaintenanceWindow.id)).where(
                MaintenanceWindow.status.in_(ACTIVE_CONFLICT_STATUSES),
                MaintenanceWindow.end_time >= now,
            )
        )
        or 0
    )
    upcoming_maintenance = list_upcoming_maintenance(db, limit=6)
    recent_activities = list_recent_activities(db, limit=10)

    return {
        "total_assets": total_assets,
        "active_assets": assets_by_status.get("active", 0),
        "assets_by_type": assets_by_type,
        "assets_by_status": assets_by_status,
        "total_locations": total_locations,
        "total_services": total_services,
        "services_by_status": services_by_status,
        "total_incidents": total_incidents,
        "open_incidents": open_incidents_count,
        "incidents_by_severity": incidents_by_severity,
        "open_incidents_by_severity": open_incidents_by_severity,
        "recent_open_incidents": recent_open_incidents,
        "upcoming_maintenance_count": upcoming_maintenance_count,
        "upcoming_maintenance": upcoming_maintenance,
        "recent_activities": recent_activities,
    }
