"""Transport-agnostic domain service for operational incidents and timeline comments."""

from __future__ import annotations

from datetime import UTC, datetime
from math import ceil
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import NotFoundError, ValidationError
from app.core.permissions import UserRole
from app.models.asset import Asset
from app.models.incident import Incident, IncidentComment
from app.models.service import Service
from app.models.user import User
from app.services.activity_service import record_activity

INCIDENT_SEVERITIES = ("critical", "high", "medium", "low")
VALID_SEVERITIES = set(INCIDENT_SEVERITIES)

INCIDENT_PRIORITIES = ("p1", "p2", "p3", "p4")
VALID_PRIORITIES = set(INCIDENT_PRIORITIES)

INCIDENT_STATUSES = ("open", "investigating", "identified", "monitoring", "resolved", "closed")
VALID_STATUSES = set(INCIDENT_STATUSES)
OPEN_STATUSES = ("open", "investigating", "identified", "monitoring")

MAX_PAGE_SIZE = 100


def _next_incident_reference(db: Session) -> str:
    """Generate the next sequential INC-XXXX reference code."""
    max_id = int(db.scalar(select(func.coalesce(func.max(Incident.id), 0))) or 0)
    candidate = max_id + 1
    while True:
        ref = f"INC-{candidate:04d}"
        exists = db.scalar(select(Incident.id).where(Incident.reference == ref))
        if exists is None:
            return ref
        candidate += 1


def _validate_assignee(db: Session, assignee_id: int | None) -> User | None:
    """Ensure an incident assignee exists, is active, and has Operator or Admin role."""
    if assignee_id is None:
        return None
    user = db.get(User, assignee_id)
    if user is None:
        raise ValidationError(f"Assignee user #{assignee_id} does not exist.", field="assignee_id")
    if not user.is_active:
        raise ValidationError("Cannot assign an incident to an inactive user.", field="assignee_id")
    if user.role not in {UserRole.ADMIN.value, UserRole.OPERATOR.value}:
        raise ValidationError(
            "Incidents can only be assigned to Operators or Administrators.",
            field="assignee_id",
        )
    return user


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


def list_incidents(
    db: Session,
    *,
    q: str | None = None,
    status: str | None = None,
    severity: str | None = None,
    priority: str | None = None,
    assignee_id: int | None = None,
    only_open: bool = False,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    """List incidents with filtering and pagination."""
    safe_page = max(1, page)
    safe_size = max(1, min(page_size, MAX_PAGE_SIZE))

    stmt = select(Incident).options(
        selectinload(Incident.reporter),
        selectinload(Incident.assignee),
        selectinload(Incident.assets),
        selectinload(Incident.services),
    )
    count_stmt = select(func.count(Incident.id))

    if q:
        pattern = f"%{q.strip()}%"
        cond = or_(
            Incident.reference.ilike(pattern),
            Incident.title.ilike(pattern),
            Incident.description.ilike(pattern),
            Incident.resolution_summary.ilike(pattern),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    if status and status in VALID_STATUSES:
        stmt = stmt.where(Incident.status == status)
        count_stmt = count_stmt.where(Incident.status == status)
    elif only_open:
        stmt = stmt.where(Incident.status.in_(OPEN_STATUSES))
        count_stmt = count_stmt.where(Incident.status.in_(OPEN_STATUSES))

    if severity and severity in VALID_SEVERITIES:
        stmt = stmt.where(Incident.severity == severity)
        count_stmt = count_stmt.where(Incident.severity == severity)

    if priority and priority in VALID_PRIORITIES:
        stmt = stmt.where(Incident.priority == priority)
        count_stmt = count_stmt.where(Incident.priority == priority)

    if assignee_id is not None:
        stmt = stmt.where(Incident.assignee_id == assignee_id)
        count_stmt = count_stmt.where(Incident.assignee_id == assignee_id)

    total = int(db.scalar(count_stmt) or 0)
    total_pages = max(1, ceil(total / safe_size)) if total > 0 else 1
    if safe_page > total_pages:
        safe_page = total_pages

    items = list(
        db.scalars(
            stmt.order_by(Incident.created_at.desc(), Incident.id.desc())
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


def get_incident_by_id(db: Session, incident_id: int) -> Incident:
    """Fetch an Incident with full relations and chronological comments."""
    inc = db.scalar(
        select(Incident)
        .options(
            selectinload(Incident.reporter),
            selectinload(Incident.assignee),
            selectinload(Incident.assets),
            selectinload(Incident.services),
            selectinload(Incident.comments).selectinload(IncidentComment.author),
        )
        .where(Incident.id == incident_id)
    )
    if inc is None:
        raise NotFoundError(f"Incident #{incident_id} not found.")
    return inc


def create_incident(
    db: Session,
    *,
    title: str,
    description: str,
    severity: str = "medium",
    priority: str = "p3",
    assignee_id: int | None = None,
    asset_ids: list[int] | None = None,
    service_ids: list[int] | None = None,
    reporter: User | None,
    ip_address: str | None = None,
) -> Incident:
    """Report a new operational incident with affected assets and services."""
    clean_title = title.strip()
    clean_desc = description.strip()
    if not clean_title or len(clean_title) > 200:
        raise ValidationError("Incident title must be between 1 and 200 characters.", field="title")
    if not clean_desc:
        raise ValidationError("Incident description is required.", field="description")
    if severity not in VALID_SEVERITIES:
        raise ValidationError(
            f"Severity must be one of: {', '.join(INCIDENT_SEVERITIES)}.", field="severity"
        )
    if priority not in VALID_PRIORITIES:
        raise ValidationError(
            f"Priority must be one of: {', '.join(INCIDENT_PRIORITIES)}.", field="priority"
        )

    assignee = _validate_assignee(db, assignee_id)
    assets = _resolve_assets(db, asset_ids or [])
    services = _resolve_services(db, service_ids or [])

    inc = Incident(
        reference=_next_incident_reference(db),
        title=clean_title,
        description=clean_desc,
        severity=severity,
        priority=priority,
        status="open",
        reporter_id=reporter.id if reporter else None,
        assignee_id=assignee.id if assignee else None,
        started_at=datetime.now(UTC),
    )
    inc.assets = assets
    inc.services = services
    db.add(inc)
    db.flush()

    record_activity(
        db,
        actor=reporter,
        action="incident.created",
        resource_type="incident",
        resource_id=inc.id,
        resource_name=f"{inc.reference}: {inc.title}",
        summary=f"Reported incident {inc.reference} ({inc.severity.upper()} / {inc.priority.upper()}): {inc.title}",
        details={
            "reference": inc.reference,
            "severity": inc.severity,
            "priority": inc.priority,
            "assignee_id": inc.assignee_id,
            "asset_ids": [a.id for a in assets],
            "service_ids": [s.id for s in services],
        },
        ip_address=ip_address,
    )
    db.commit()
    return get_incident_by_id(db, inc.id)


def update_incident(
    db: Session,
    incident_id: int,
    *,
    title: str | None = None,
    description: str | None = None,
    severity: str | None = None,
    priority: str | None = None,
    status: str | None = None,
    assignee_id: int | None = ...,  # type: ignore[assignment]
    resolution_summary: str | None = ...,  # type: ignore[assignment]
    asset_ids: list[int] | None = None,
    service_ids: list[int] | None = None,
    actor: User | None,
    ip_address: str | None = None,
) -> Incident:
    """Update incident state, assignment, resolution, and affected resources with timeline logging."""
    inc = get_incident_by_id(db, incident_id)
    changes: dict[str, Any] = {}
    timeline_notes: list[tuple[str, str]] = []
    now = datetime.now(UTC)

    if title is not None:
        clean_title = title.strip()
        if not clean_title or len(clean_title) > 200:
            raise ValidationError("Incident title must be between 1 and 200 characters.", field="title")
        if clean_title != inc.title:
            changes["title"] = {"old": inc.title, "new": clean_title}
            inc.title = clean_title

    if description is not None:
        clean_desc = description.strip()
        if not clean_desc:
            raise ValidationError("Incident description cannot be empty.", field="description")
        if clean_desc != inc.description:
            changes["description"] = "updated"
            inc.description = clean_desc

    if severity is not None and severity != inc.severity:
        if severity not in VALID_SEVERITIES:
            raise ValidationError(
                f"Severity must be one of: {', '.join(INCIDENT_SEVERITIES)}.", field="severity"
            )
        changes["severity"] = {"old": inc.severity, "new": severity}
        timeline_notes.append(("status_change", f"Severity changed from {inc.severity} to {severity}."))
        inc.severity = severity

    if priority is not None and priority != inc.priority:
        if priority not in VALID_PRIORITIES:
            raise ValidationError(
                f"Priority must be one of: {', '.join(INCIDENT_PRIORITIES)}.", field="priority"
            )
        changes["priority"] = {"old": inc.priority, "new": priority}
        timeline_notes.append(("status_change", f"Priority changed from {inc.priority.upper()} to {priority.upper()}."))
        inc.priority = priority

    if assignee_id is not ... and assignee_id != inc.assignee_id:
        assignee = _validate_assignee(db, assignee_id)
        changes["assignee_id"] = {"old": inc.assignee_id, "new": assignee_id}
        assignee_label = f"{assignee.full_name} (@{assignee.username})" if assignee else "Unassigned"
        timeline_notes.append(("assignment", f"Incident assigned to {assignee_label}."))
        inc.assignee_id = assignee_id

    if resolution_summary is not ...:
        clean_res = (
            resolution_summary.strip()
            if isinstance(resolution_summary, str) and resolution_summary.strip()
            else None
        )
        if clean_res != inc.resolution_summary:
            changes["resolution_summary"] = "updated"
            inc.resolution_summary = clean_res

    if status is not None and status != inc.status:
        if status not in VALID_STATUSES:
            raise ValidationError(
                f"Status must be one of: {', '.join(INCIDENT_STATUSES)}.", field="status"
            )
        old_status = inc.status
        changes["status"] = {"old": old_status, "new": status}
        inc.status = status
        if status == "resolved":
            inc.resolved_at = inc.resolved_at or now
            note = f"Status changed from {old_status} to resolved."
            if inc.resolution_summary:
                note = f"{note}\nResolution: {inc.resolution_summary}"
            timeline_notes.append(("resolution", note))
        elif status == "closed":
            inc.resolved_at = inc.resolved_at or now
            inc.closed_at = now
            timeline_notes.append(("status_change", f"Incident closed (previous status: {old_status})."))
        else:
            if old_status in {"resolved", "closed"}:
                inc.resolved_at = None
                inc.closed_at = None
            timeline_notes.append(("status_change", f"Status changed from {old_status} to {status}."))

    if asset_ids is not None:
        assets = _resolve_assets(db, asset_ids)
        old_ids = sorted(a.id for a in inc.assets)
        new_ids = sorted(a.id for a in assets)
        if old_ids != new_ids:
            changes["asset_ids"] = {"old": old_ids, "new": new_ids}
            inc.assets = assets

    if service_ids is not None:
        services = _resolve_services(db, service_ids)
        old_sids = sorted(s.id for s in inc.services)
        new_sids = sorted(s.id for s in services)
        if old_sids != new_sids:
            changes["service_ids"] = {"old": old_sids, "new": new_sids}
            inc.services = services

    for ctype, body in timeline_notes:
        db.add(
            IncidentComment(
                incident_id=inc.id,
                author_id=actor.id if actor else None,
                comment_type=ctype,
                body=body,
            )
        )

    if changes:
        action = "incident.updated"
        if "status" in changes and inc.status == "resolved":
            action = "incident.resolved"
        elif "assignee_id" in changes and len(changes) == 1:
            action = "incident.assigned"

        record_activity(
            db,
            actor=actor,
            action=action,
            resource_type="incident",
            resource_id=inc.id,
            resource_name=f"{inc.reference}: {inc.title}",
            summary=f"Updated incident {inc.reference} ({', '.join(sorted(changes.keys()))})",
            details=changes,
            ip_address=ip_address,
        )
        db.commit()

    return get_incident_by_id(db, inc.id)


def add_incident_comment(
    db: Session,
    incident_id: int,
    *,
    body: str,
    author: User,
    ip_address: str | None = None,
) -> IncidentComment:
    """Append a comment update to an incident's timeline."""
    inc = get_incident_by_id(db, incident_id)
    clean_body = body.strip()
    if not clean_body or len(clean_body) > 4000:
        raise ValidationError("Comment must be between 1 and 4,000 characters.", field="body")

    comment = IncidentComment(
        incident_id=inc.id,
        author_id=author.id,
        comment_type="comment",
        body=clean_body,
    )
    db.add(comment)
    db.flush()

    record_activity(
        db,
        actor=author,
        action="incident.commented",
        resource_type="incident",
        resource_id=inc.id,
        resource_name=f"{inc.reference}: {inc.title}",
        summary=f"Commented on incident {inc.reference}",
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(comment)
    return comment


def delete_incident(
    db: Session,
    incident_id: int,
    *,
    actor: User | None,
    ip_address: str | None = None,
) -> None:
    """Delete an incident and record the deletion."""
    inc = get_incident_by_id(db, incident_id)
    ref = inc.reference
    title = inc.title
    db.delete(inc)
    record_activity(
        db,
        actor=actor,
        action="incident.deleted",
        resource_type="incident",
        resource_id=incident_id,
        resource_name=f"{ref}: {title}",
        summary=f"Deleted incident {ref}: {title}",
        ip_address=ip_address,
    )
    db.commit()
