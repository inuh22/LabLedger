"""REST API endpoint for live operational dashboard metrics."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.dependencies import AuthContext, require_api_permission
from app.schemas.activity import ActivityLogRead
from app.schemas.dashboard import DashboardOverviewRead
from app.schemas.incident import IncidentRead
from app.schemas.maintenance import MaintenanceRead
from app.services import dashboard_service

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("", response_model=DashboardOverviewRead)
def api_dashboard(
    _auth: Annotated[AuthContext, Depends(require_api_permission("dashboard:read"))],
    db: Annotated[Session, Depends(get_db)],
) -> DashboardOverviewRead:
    """Return live aggregated operational overview metrics."""
    data = dashboard_service.get_dashboard_overview(db)
    return DashboardOverviewRead(
        total_assets=data["total_assets"],
        active_assets=data["active_assets"],
        assets_by_type=data["assets_by_type"],
        assets_by_status=data["assets_by_status"],
        total_locations=data["total_locations"],
        total_services=data["total_services"],
        services_by_status=data["services_by_status"],
        total_incidents=data["total_incidents"],
        open_incidents=data["open_incidents"],
        incidents_by_severity=data["incidents_by_severity"],
        open_incidents_by_severity=data["open_incidents_by_severity"],
        recent_open_incidents=[IncidentRead.model_validate(i) for i in data["recent_open_incidents"]],
        upcoming_maintenance_count=data["upcoming_maintenance_count"],
        upcoming_maintenance=[
            MaintenanceRead.model_validate(m) for m in data["upcoming_maintenance"]
        ],
        recent_activities=[ActivityLogRead.model_validate(a) for a in data["recent_activities"]],
    )
