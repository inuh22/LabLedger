"""Transport-agnostic domain service for scheduled maintenance windows with conflict detection."""

from __future__ import annotations

from datetime import UTC, datetime
from math import ceil
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.asset import Asset
from app.models.maintenance import MaintenanceWindow
from app.models.service import Service
from app.models.user import User
from app.services.activity_service import record_activity
from app.services.setting_service import get_setting_value

MAINTENANCE_STATUSES = ("scheduled", "in_progress", "completed", "cancelled")
VALID_STATUSES = set(MAINTENANCE_STATUSES)
ACTIVE_CONFLICT_STATUSES = ("scheduled", "in_progress")
MAX_PAGE_SIZE = 100


def _ensure_utc(dt: datetime) -> datetime:
    """Normalize incoming or SQLite-loaded datetimes to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _next_maintenance_reference(db: Session) -> str:
    """Generate the next sequential MNT-XXXX reference code."""
    max_id = int(db.scalar(select(func.coalesce(func.max(MaintenanceWindow.id), 0))) or 0)
    candidate = max_id + 1
    while True:
        ref = f"MNT-{candidate:04d}"
        if db.scalar(select(MaintenanceWindow.id).where(MaintenanceWindow.reference == ref)) is None:
            return ref
        candidate += 1


def _resolve_assets(db: Session, asset_ids: list[int]) -> list[Asset]:
    unique_ids = sorted(set(asset_ids))
    if not unique_ids:
        return []
    rows = list(db.scalars(select(Asset).where(Asset.id.in_(unique_ids))))
    found = {a.id for a in rows}
    missing = [aid for aid in unique_ids if aid not in found]
    if missing:
        raise ValidationError(f"Unknown asset IDs: {missing}.", field="asset_ids")
    return rows


def _resolve_services(db: Session, service_ids: list[int]) -> list[Service]:
    unique_ids = sorted(set(service_ids))
    if not unique_ids:
        return []
    rows = list(db.scalars(select(Service).where(Service.id.in_(unique_ids))))
    found = {s.id for s in rows}
    missing = [sid for sid in unique_ids if sid not in found]
    if missing:
        raise ValidationError(f"Unknown service IDs: {missing}.", field="service_ids")
    return rows


def _validate_time_range(start_time: datetime, end_time: datetime) -> tuple[datetime, datetime]:
    """Ensure maintenance window has a valid, positive-duration UTC time range."""
    start_utc = _ensure_utc(start_time)
    end_utc = _ensure_utc(end_time)
    if end_utc <= start_utc:
        raise ValidationError(
            "Maintenance end time must be strictly after start time.",
            field="end_time",
        )
    return start_utc, end_utc


def _check_scheduling_conflicts(
    db: Session,
    *,
    start_time: datetime,
    end_time: datetime,
    asset_ids: list[int],
    service_ids: list[int],
    status: str,
    exclude_id: int | None = None,
) -> None:
    """Reject overlapping scheduled/in-progress windows that share any affected asset or service."""
    if status not in ACTIVE_CONFLICT_STATUSES:
        return
    if not get_setting_value(db, "maintenance_conflict_check", True):
        return
    if not asset_ids and not service_ids:
        return

    stmt = (
        select(MaintenanceWindow)
        .options(selectinload(MaintenanceWindow.assets), selectinload(MaintenanceWindow.services))
        .where(MaintenanceWindow.status.in_(ACTIVE_CONFLICT_STATUSES))
    )
    if exclude_id is not None:
        stmt = stmt.where(MaintenanceWindow.id != exclude_id)

    candidates = list(db.scalars(stmt))
    req_assets = set(asset_ids)
    req_services = set(service_ids)

    for existing in candidates:
        ex_start = _ensure_utc(existing.start_time)
        ex_end = _ensure_utc(existing.end_time)
        # Overlap test for half-open intervals [start, end)
        if not (start_time < ex_end and end_time > ex_start):
            continue

        shared_assets = [a.name for a in existing.assets if a.id in req_assets]
        shared_services = [s.name for s in existing.services if s.id in req_services]
        if shared_assets or shared_services:
            overlap_parts: list[str] = []
            if shared_assets:
                overlap_parts.append(f"assets: {', '.join(shared_assets)}")
            if shared_services:
                overlap_parts.append(f"services: {', '.join(shared_services)}")
            raise ConflictError(
                f"Scheduling conflict with {existing.reference} ('{existing.title}') overlapping on {'; '.join(overlap_parts)}."
            )


def list_maintenance_windows(
    db: Session,
    *,
    q: str | None = None,
    status: str | None = None,
    upcoming_only: bool = False,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    """List maintenance windows with filtering and pagination."""
    safe_page = max(1, page)
    safe_size = max(1, min(page_size, MAX_PAGE_SIZE))

    stmt = select(MaintenanceWindow).options(
        selectinload(MaintenanceWindow.created_by),
        selectinload(MaintenanceWindow.assigned_to),
        selectinload(MaintenanceWindow.assets),
        selectinload(MaintenanceWindow.services),
    )
    count_stmt = select(func.count(MaintenanceWindow.id))

    if q:
        pattern = f"%{q.strip()}%"
        cond = or_(
            MaintenanceWindow.reference.ilike(pattern),
            MaintenanceWindow.title.ilike(pattern),
            MaintenanceWindow.description.ilike(pattern),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    if status and status in VALID_STATUSES:
        stmt = stmt.where(MaintenanceWindow.status == status)
        count_stmt = count_stmt.where(MaintenanceWindow.status == status)

    if upcoming_only:
        now = datetime.now(UTC)
        cond_up = MaintenanceWindow.status.in_(ACTIVE_CONFLICT_STATUSES) & (
            MaintenanceWindow.end_time >= now
        )
        stmt = stmt.where(cond_up)
        count_stmt = count_stmt.where(cond_up)

    total = int(db.scalar(count_stmt) or 0)
    total_pages = max(1, ceil(total / safe_size)) if total > 0 else 1
    if safe_page > total_pages:
        safe_page = total_pages

    items = list(
        db.scalars(
            stmt.order_by(MaintenanceWindow.start_time.asc(), MaintenanceWindow.id.desc())
            .offset((safe_page - 1) * safe_size)
            .limit(safe_size)
        )
    )
    return {
        "items": items,
        "total": total,
        "page": safe_page,
        "page_size": safe_size,
        "total_pages": total_pages,
    }


def list_upcoming_maintenance(db: Session, *, limit: int = 5) -> list[MaintenanceWindow]:
    """Return active or upcoming maintenance windows for dashboard display."""
    now = datetime.now(UTC)
    return list(
        db.scalars(
            select(MaintenanceWindow)
            .options(
                selectinload(MaintenanceWindow.assets),
                selectinload(MaintenanceWindow.services),
                selectinload(MaintenanceWindow.assigned_to),
            )
            .where(
                MaintenanceWindow.status.in_(ACTIVE_CONFLICT_STATUSES),
                MaintenanceWindow.end_time >= now,
            )
            .order_by(MaintenanceWindow.start_time.asc())
            .limit(limit)
        )
    )


def get_maintenance_by_id(db: Session, maintenance_id: int) -> MaintenanceWindow:
    """Fetch a single MaintenanceWindow with all relations or raise NotFoundError."""
    mnt = db.scalar(
        select(MaintenanceWindow)
        .options(
            selectinload(MaintenanceWindow.created_by),
            selectinload(MaintenanceWindow.assigned_to),
            selectinload(MaintenanceWindow.assets),
            selectinload(MaintenanceWindow.services),
        )
        .where(MaintenanceWindow.id == maintenance_id)
    )
    if mnt is None:
        raise NotFoundError(f"Maintenance window #{maintenance_id} not found.")
    return mnt


def create_maintenance(
    db: Session,
    *,
    title: str,
    start_time: datetime,
    end_time: datetime,
    description: str | None = None,
    status: str = "scheduled",
    assigned_to_id: int | None = None,
    asset_ids: list[int] | None = None,
    service_ids: list[int] | None = None,
    actor: User | None,
    ip_address: str | None = None,
) -> MaintenanceWindow:
    """Schedule a new maintenance window after validating range, targets, and conflicts."""
    clean_title = title.strip()
    if not clean_title or len(clean_title) > 200:
        raise ValidationError("Maintenance title must be between 1 and 200 characters.", field="title")
    if status not in VALID_STATUSES:
        raise ValidationError(
            f"Status must be one of: {', '.join(MAINTENANCE_STATUSES)}.", field="status"
        )

    start_utc, end_utc = _validate_time_range(start_time, end_time)

    assets = _resolve_assets(db, asset_ids or [])
    services = _resolve_services(db, service_ids or [])
    if not assets and not services:
        raise ValidationError(
            "Select at least one affected infrastructure asset or service.",
            field="asset_ids",
        )

    if assigned_to_id is not None and db.get(User, assigned_to_id) is None:
        raise ValidationError(f"Assigned user #{assigned_to_id} does not exist.", field="assigned_to_id")

    _check_scheduling_conflicts(
        db,
        start_time=start_utc,
        end_time=end_utc,
        asset_ids=[a.id for a in assets],
        service_ids=[s.id for s in services],
        status=status,
    )

    mnt = MaintenanceWindow(
        reference=_next_maintenance_reference(db),
        title=clean_title,
        description=description.strip() if description and description.strip() else None,
        status=status,
        start_time=start_utc,
        end_time=end_utc,
        created_by_id=actor.id if actor else None,
        assigned_to_id=assigned_to_id,
    )
    mnt.assets = assets
    mnt.services = services
    db.add(mnt)
    db.flush()

    record_activity(
        db,
        actor=actor,
        action="maintenance.scheduled",
        resource_type="maintenance",
        resource_id=mnt.id,
        resource_name=f"{mnt.reference}: {mnt.title}",
        summary=f"Scheduled maintenance {mnt.reference}: {mnt.title} ({start_utc.strftime('%Y-%m-%d %H:%M UTC')})",
        details={
            "reference": mnt.reference,
            "start_time": start_utc.isoformat(),
            "end_time": end_utc.isoformat(),
            "status": mnt.status,
            "asset_ids": [a.id for a in assets],
            "service_ids": [s.id for s in services],
        },
        ip_address=ip_address,
    )
    db.commit()
    return get_maintenance_by_id(db, mnt.id)


def update_maintenance(
    db: Session,
    maintenance_id: int,
    *,
    title: str | None = None,
    description: str | None = ...,  # type: ignore[assignment]
    status: str | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    assigned_to_id: int | None = ...,  # type: ignore[assignment]
    asset_ids: list[int] | None = None,
    service_ids: list[int] | None = None,
    actor: User | None,
    ip_address: str | None = None,
) -> MaintenanceWindow:
    """Update a maintenance window while re-validating time ranges and scheduling conflicts."""
    mnt = get_maintenance_by_id(db, maintenance_id)
    changes: dict[str, Any] = {}

    next_start = _ensure_utc(start_time) if start_time is not None else _ensure_utc(mnt.start_time)
    next_end = _ensure_utc(end_time) if end_time is not None else _ensure_utc(mnt.end_time)
    next_start, next_end = _validate_time_range(next_start, next_end)

    next_status = status if status is not None else mnt.status
    if next_status not in VALID_STATUSES:
        raise ValidationError(
            f"Status must be one of: {', '.join(MAINTENANCE_STATUSES)}.", field="status"
        )

    next_assets = _resolve_assets(db, asset_ids) if asset_ids is not None else list(mnt.assets)
    next_services = _resolve_services(db, service_ids) if service_ids is not None else list(mnt.services)
    if not next_assets and not next_services:
        raise ValidationError(
            "A maintenance window must affect at least one asset or service.",
            field="asset_ids",
        )

    _check_scheduling_conflicts(
        db,
        start_time=next_start,
        end_time=next_end,
        asset_ids=[a.id for a in next_assets],
        service_ids=[s.id for s in next_services],
        status=next_status,
        exclude_id=mnt.id,
    )

    if title is not None:
        clean_title = title.strip()
        if not clean_title or len(clean_title) > 200:
            raise ValidationError("Maintenance title must be between 1 and 200 characters.", field="title")
        if clean_title != mnt.title:
            changes["title"] = {"old": mnt.title, "new": clean_title}
            mnt.title = clean_title

    if description is not ...:
        clean_desc = description.strip() if isinstance(description, str) and description.strip() else None
        if clean_desc != mnt.description:
            changes["description"] = "updated"
            mnt.description = clean_desc

    if next_status != mnt.status:
        changes["status"] = {"old": mnt.status, "new": next_status}
        mnt.status = next_status

    if next_start != _ensure_utc(mnt.start_time):
        changes["start_time"] = next_start.isoformat()
        mnt.start_time = next_start

    if next_end != _ensure_utc(mnt.end_time):
        changes["end_time"] = next_end.isoformat()
        mnt.end_time = next_end

    if assigned_to_id is not ...:
        if assigned_to_id is not None and db.get(User, assigned_to_id) is None:
            raise ValidationError(f"Assigned user #{assigned_to_id} does not exist.", field="assigned_to_id")
        if assigned_to_id != mnt.assigned_to_id:
            changes["assigned_to_id"] = assigned_to_id
            mnt.assigned_to_id = assigned_to_id

    if asset_ids is not None:
        old_a = sorted(a.id for a in mnt.assets)
        new_a = sorted(a.id for a in next_assets)
        if old_a != new_a:
            changes["asset_ids"] = {"old": old_a, "new": new_a}
            mnt.assets = next_assets

    if service_ids is not None:
        old_s = sorted(s.id for s in mnt.services)
        new_s = sorted(s.id for s in next_services)
        if old_s != new_s:
            changes["service_ids"] = {"old": old_s, "new": new_s}
            mnt.services = next_services

    if changes:
        record_activity(
            db,
            actor=actor,
            action="maintenance.updated",
            resource_type="maintenance",
            resource_id=mnt.id,
            resource_name=f"{mnt.reference}: {mnt.title}",
            summary=f"Updated maintenance {mnt.reference} ({', '.join(sorted(changes.keys()))})",
            details=changes,
            ip_address=ip_address,
        )
        db.commit()

    return get_maintenance_by_id(db, mnt.id)


def delete_maintenance(
    db: Session,
    maintenance_id: int,
    *,
    actor: User | None,
    ip_address: str | None = None,
) -> None:
    """Delete a maintenance window and record the audit event."""
    mnt = get_maintenance_by_id(db, maintenance_id)
    ref = mnt.reference
    title = mnt.title
    db.delete(mnt)
    record_activity(
        db,
        actor=actor,
        action="maintenance.deleted",
        resource_type="maintenance",
        resource_id=maintenance_id,
        resource_name=f"{ref}: {title}",
        summary=f"Deleted maintenance window {ref}: {title}",
        ip_address=ip_address,
    )
    db.commit()
