"""Activity audit log recording and querying service."""

from __future__ import annotations

import json
from math import ceil
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.activity_log import ActivityLog
from app.models.user import User

MAX_PAGE_SIZE = 100


def record_activity(
    db: Session,
    *,
    actor: User | None,
    action: str,
    resource_type: str,
    summary: str,
    resource_id: int | None = None,
    resource_name: str | None = None,
    details: dict[str, Any] | None = None,
    ip_address: str | None = None,
    commit: bool = False,
) -> ActivityLog:
    """Append an immutable audit log entry to the current session."""
    entry = ActivityLog(
        actor_id=actor.id if actor is not None else None,
        actor_username=actor.username if actor is not None else "system",
        action=action[:64],
        resource_type=resource_type[:64],
        resource_id=resource_id,
        resource_name=resource_name[:200] if resource_name else None,
        summary=summary[:500],
        details_json=json.dumps(details, default=str, sort_keys=True) if details else None,
        ip_address=ip_address[:64] if ip_address else None,
    )
    db.add(entry)
    if commit:
        db.commit()
        db.refresh(entry)
    return entry


def list_activities(
    db: Session,
    *,
    action: str | None = None,
    resource_type: str | None = None,
    actor_id: int | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    """Return paginated activity log entries with optional filtering."""
    safe_page = max(1, page)
    safe_size = max(1, min(page_size, MAX_PAGE_SIZE))

    stmt = select(ActivityLog)
    count_stmt = select(func.count(ActivityLog.id))

    if action:
        stmt = stmt.where(ActivityLog.action == action)
        count_stmt = count_stmt.where(ActivityLog.action == action)
    if resource_type:
        stmt = stmt.where(ActivityLog.resource_type == resource_type)
        count_stmt = count_stmt.where(ActivityLog.resource_type == resource_type)
    if actor_id is not None:
        stmt = stmt.where(ActivityLog.actor_id == actor_id)
        count_stmt = count_stmt.where(ActivityLog.actor_id == actor_id)
    if q:
        pattern = f"%{q.strip()}%"
        cond = or_(
            ActivityLog.summary.ilike(pattern),
            ActivityLog.actor_username.ilike(pattern),
            ActivityLog.resource_name.ilike(pattern),
            ActivityLog.action.ilike(pattern),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = int(db.scalar(count_stmt) or 0)
    total_pages = max(1, ceil(total / safe_size)) if total > 0 else 1
    if safe_page > total_pages:
        safe_page = total_pages

    items = list(
        db.scalars(
            stmt.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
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


def list_recent_activities(db: Session, *, limit: int = 10) -> list[ActivityLog]:
    """Return the most recent audit log entries for dashboard display."""
    safe_limit = max(1, min(limit, 50))
    return list(
        db.scalars(
            select(ActivityLog)
            .order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
            .limit(safe_limit)
        )
    )


def list_distinct_filters(db: Session) -> dict[str, list[str]]:
    """Return distinct action and resource_type values present in activity logs."""
    actions = list(db.scalars(select(ActivityLog.action).distinct().order_by(ActivityLog.action)))
    resource_types = list(
        db.scalars(select(ActivityLog.resource_type).distinct().order_by(ActivityLog.resource_type))
    )
    return {"actions": actions, "resource_types": resource_types}
