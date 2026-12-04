"""Transport-agnostic domain service for physical locations (data centers, buildings, rooms, racks)."""

from __future__ import annotations

from math import ceil
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.asset import Asset
from app.models.location import Location
from app.models.user import User
from app.services.activity_service import record_activity

LOCATION_TYPES = ("datacenter", "building", "room", "rack")
VALID_LOCATION_TYPES = set(LOCATION_TYPES)
MAX_PAGE_SIZE = 100


def build_location_path(location: Location, by_id: dict[int, Location]) -> str:
    """Construct a human-readable hierarchical breadcrumb for a location."""
    parts: list[str] = []
    seen: set[int] = set()
    cur: Location | None = location
    while cur is not None and cur.id not in seen:
        seen.add(cur.id)
        parts.append(cur.name)
        cur = by_id.get(cur.parent_id) if cur.parent_id is not None else None
    return " / ".join(reversed(parts))


def list_all_locations(db: Session) -> list[Location]:
    """Return every location ordered by type and name (for dropdowns and hierarchy views)."""
    return list(
        db.scalars(
            select(Location)
            .options(selectinload(Location.parent))
            .order_by(Location.location_type.asc(), Location.name.asc())
        )
    )


def list_locations(
    db: Session,
    *,
    q: str | None = None,
    location_type: str | None = None,
    parent_id: int | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    """Return paginated locations with asset counts and hierarchical paths."""
    safe_page = max(1, page)
    safe_size = max(1, min(page_size, MAX_PAGE_SIZE))

    stmt = select(Location).options(selectinload(Location.parent))
    count_stmt = select(func.count(Location.id))

    if q:
        pattern = f"%{q.strip()}%"
        cond = or_(
            Location.name.ilike(pattern),
            Location.code.ilike(pattern),
            Location.address.ilike(pattern),
            Location.description.ilike(pattern),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if location_type and location_type in VALID_LOCATION_TYPES:
        stmt = stmt.where(Location.location_type == location_type)
        count_stmt = count_stmt.where(Location.location_type == location_type)
    if parent_id is not None:
        stmt = stmt.where(Location.parent_id == parent_id)
        count_stmt = count_stmt.where(Location.parent_id == parent_id)

    total = int(db.scalar(count_stmt) or 0)
    total_pages = max(1, ceil(total / safe_size)) if total > 0 else 1
    if safe_page > total_pages:
        safe_page = total_pages

    items = list(
        db.scalars(
            stmt.order_by(Location.name.asc(), Location.id.asc())
            .offset((safe_page - 1) * safe_size)
            .limit(safe_size)
        )
    )

    all_locs = {loc.id: loc for loc in db.scalars(select(Location))}
    asset_counts = dict(
        db.execute(
            select(Asset.location_id, func.count(Asset.id))
            .where(Asset.location_id.is_not(None))
            .group_by(Asset.location_id)
        ).all()
    )
    paths = {loc.id: build_location_path(loc, all_locs) for loc in items}

    return {
        "items": items,
        "paths": paths,
        "asset_counts": asset_counts,
        "total": total,
        "page": safe_page,
        "page_size": safe_size,
        "total_pages": total_pages,
    }


def get_location_by_id(db: Session, location_id: int) -> Location:
    """Return a Location with parent, children, and assigned assets or raise NotFoundError."""
    loc = db.scalar(
        select(Location)
        .options(
            selectinload(Location.parent),
            selectinload(Location.children),
            selectinload(Location.assets),
        )
        .where(Location.id == location_id)
    )
    if loc is None:
        raise NotFoundError(f"Location #{location_id} not found.")
    return loc


def _check_parent_cycle(db: Session, location_id: int | None, parent_id: int | None) -> None:
    """Ensure parent assignment exists and never introduces a hierarchy cycle."""
    if parent_id is None:
        return
    if location_id is not None and parent_id == location_id:
        raise ConflictError("A location cannot be its own parent.")

    all_parents = dict(db.execute(select(Location.id, Location.parent_id)).all())
    if parent_id not in all_parents:
        raise ValidationError(f"Parent location #{parent_id} does not exist.", field="parent_id")

    seen: set[int] = set()
    cur: int | None = parent_id
    while cur is not None:
        if location_id is not None and cur == location_id:
            raise ConflictError("Circular location hierarchy detected.")
        if cur in seen:
            break
        seen.add(cur)
        cur = all_parents.get(cur)


def create_location(
    db: Session,
    *,
    name: str,
    location_type: str,
    code: str | None = None,
    parent_id: int | None = None,
    address: str | None = None,
    capacity_units: int | None = None,
    description: str | None = None,
    actor: User | None,
    ip_address: str | None = None,
) -> Location:
    """Create a new physical location and record an audit event."""
    clean_name = name.strip()
    if not clean_name or len(clean_name) > 120:
        raise ValidationError("Location name must be between 1 and 120 characters.", field="name")
    if location_type not in VALID_LOCATION_TYPES:
        raise ValidationError(
            f"Location type must be one of: {', '.join(LOCATION_TYPES)}.",
            field="location_type",
        )
    clean_code = code.strip().upper() if code and code.strip() else None
    if clean_code:
        if len(clean_code) > 64:
            raise ValidationError("Location code must be 64 characters or fewer.", field="code")
        exists = db.scalar(select(Location).where(func.upper(Location.code) == clean_code))
        if exists is not None:
            raise ConflictError(f"Location code '{clean_code}' is already in use.")

    if capacity_units is not None and (capacity_units < 1 or capacity_units > 10000):
        raise ValidationError("Capacity units must be between 1 and 10,000.", field="capacity_units")

    _check_parent_cycle(db, None, parent_id)

    loc = Location(
        name=clean_name,
        location_type=location_type,
        code=clean_code,
        parent_id=parent_id,
        address=address.strip()[:255] if address and address.strip() else None,
        capacity_units=capacity_units,
        description=description.strip() if description and description.strip() else None,
    )
    db.add(loc)
    db.flush()

    record_activity(
        db,
        actor=actor,
        action="location.created",
        resource_type="location",
        resource_id=loc.id,
        resource_name=loc.name,
        summary=f"Created {loc.location_type} location '{loc.name}'",
        details={"location_type": loc.location_type, "code": loc.code, "parent_id": loc.parent_id},
        ip_address=ip_address,
    )
    db.commit()
    return get_location_by_id(db, loc.id)


def update_location(
    db: Session,
    location_id: int,
    *,
    name: str | None = None,
    location_type: str | None = None,
    code: str | None = ...,  # type: ignore[assignment]
    parent_id: int | None = ...,  # type: ignore[assignment]
    address: str | None = ...,  # type: ignore[assignment]
    capacity_units: int | None = ...,  # type: ignore[assignment]
    description: str | None = ...,  # type: ignore[assignment]
    actor: User | None,
    ip_address: str | None = None,
) -> Location:
    """Update a physical location with hierarchy cycle validation and audit logging."""
    loc = get_location_by_id(db, location_id)
    changes: dict[str, Any] = {}

    if name is not None:
        clean_name = name.strip()
        if not clean_name or len(clean_name) > 120:
            raise ValidationError("Location name must be between 1 and 120 characters.", field="name")
        if clean_name != loc.name:
            changes["name"] = {"old": loc.name, "new": clean_name}
            loc.name = clean_name

    if location_type is not None:
        if location_type not in VALID_LOCATION_TYPES:
            raise ValidationError(
                f"Location type must be one of: {', '.join(LOCATION_TYPES)}.",
                field="location_type",
            )
        if location_type != loc.location_type:
            changes["location_type"] = {"old": loc.location_type, "new": location_type}
            loc.location_type = location_type

    if code is not ...:
        clean_code = code.strip().upper() if isinstance(code, str) and code.strip() else None
        if clean_code != loc.code:
            if clean_code:
                exists = db.scalar(
                    select(Location).where(
                        func.upper(Location.code) == clean_code, Location.id != loc.id
                    )
                )
                if exists is not None:
                    raise ConflictError(f"Location code '{clean_code}' is already in use.")
            changes["code"] = {"old": loc.code, "new": clean_code}
            loc.code = clean_code

    if parent_id is not ...:
        if parent_id != loc.parent_id:
            _check_parent_cycle(db, loc.id, parent_id)
            changes["parent_id"] = {"old": loc.parent_id, "new": parent_id}
            loc.parent_id = parent_id

    if address is not ...:
        clean_addr = address.strip()[:255] if isinstance(address, str) and address.strip() else None
        if clean_addr != loc.address:
            changes["address"] = clean_addr
            loc.address = clean_addr

    if capacity_units is not ...:
        if capacity_units is not None and (capacity_units < 1 or capacity_units > 10000):
            raise ValidationError("Capacity units must be between 1 and 10,000.", field="capacity_units")
        if capacity_units != loc.capacity_units:
            changes["capacity_units"] = capacity_units
            loc.capacity_units = capacity_units

    if description is not ...:
        clean_desc = description.strip() if isinstance(description, str) and description.strip() else None
        if clean_desc != loc.description:
            changes["description"] = "updated"
            loc.description = clean_desc

    if changes:
        record_activity(
            db,
            actor=actor,
            action="location.updated",
            resource_type="location",
            resource_id=loc.id,
            resource_name=loc.name,
            summary=f"Updated location '{loc.name}' ({', '.join(sorted(changes.keys()))})",
            details=changes,
            ip_address=ip_address,
        )
        db.commit()

    return get_location_by_id(db, loc.id)


def delete_location(
    db: Session,
    location_id: int,
    *,
    actor: User | None,
    ip_address: str | None = None,
) -> None:
    """Delete a location (assets and child locations are safely unlinked via ON DELETE SET NULL)."""
    loc = get_location_by_id(db, location_id)
    loc_name = loc.name
    loc_type = loc.location_type
    db.delete(loc)
    record_activity(
        db,
        actor=actor,
        action="location.deleted",
        resource_type="location",
        resource_id=location_id,
        resource_name=loc_name,
        summary=f"Deleted {loc_type} location '{loc_name}'",
        ip_address=ip_address,
    )
    db.commit()
