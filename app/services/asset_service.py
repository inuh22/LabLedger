"""Transport-agnostic domain service for infrastructure assets with search, filter, sort, and pagination."""

from __future__ import annotations

from math import ceil
from typing import Any

from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.security import validate_ip_address
from app.models.asset import Asset
from app.models.location import Location
from app.models.user import User
from app.services.activity_service import record_activity

ASSET_TYPES = (
    "physical_server",
    "virtual_machine",
    "container",
    "router",
    "switch",
    "storage_device",
)
VALID_ASSET_TYPES = set(ASSET_TYPES)

ASSET_STATUSES = ("active", "maintenance", "degraded", "offline", "decommissioned")
VALID_ASSET_STATUSES = set(ASSET_STATUSES)

SORTABLE_COLUMNS = {
    "name": Asset.name,
    "hostname": Asset.hostname,
    "ip_address": Asset.ip_address,
    "asset_type": Asset.asset_type,
    "status": Asset.status,
    "operating_system": Asset.operating_system,
    "created_at": Asset.created_at,
    "updated_at": Asset.updated_at,
}

MAX_PAGE_SIZE = 100


def list_all_assets(db: Session) -> list[Asset]:
    """Return all assets ordered by name (for multi-select associations)."""
    return list(db.scalars(select(Asset).order_by(Asset.name.asc())))


def list_assets(
    db: Session,
    *,
    q: str | None = None,
    asset_type: str | None = None,
    status: str | None = None,
    location_id: int | None = None,
    sort_by: str = "name",
    sort_dir: str = "asc",
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    """Search, filter, sort, and paginate infrastructure assets."""
    safe_page = max(1, page)
    safe_size = max(1, min(page_size, MAX_PAGE_SIZE))

    stmt = select(Asset).options(selectinload(Asset.location))
    count_stmt = select(func.count(Asset.id))

    if q:
        pattern = f"%{q.strip()}%"
        cond = or_(
            Asset.name.ilike(pattern),
            Asset.hostname.ilike(pattern),
            Asset.ip_address.ilike(pattern),
            Asset.asset_tag.ilike(pattern),
            Asset.operating_system.ilike(pattern),
            Asset.serial_number.ilike(pattern),
            Asset.description.ilike(pattern),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    if asset_type and asset_type in VALID_ASSET_TYPES:
        stmt = stmt.where(Asset.asset_type == asset_type)
        count_stmt = count_stmt.where(Asset.asset_type == asset_type)

    if status and status in VALID_ASSET_STATUSES:
        stmt = stmt.where(Asset.status == status)
        count_stmt = count_stmt.where(Asset.status == status)

    if location_id is not None:
        stmt = stmt.where(Asset.location_id == location_id)
        count_stmt = count_stmt.where(Asset.location_id == location_id)

    total = int(db.scalar(count_stmt) or 0)
    total_pages = max(1, ceil(total / safe_size)) if total > 0 else 1
    if safe_page > total_pages:
        safe_page = total_pages

    col = SORTABLE_COLUMNS.get(sort_by, Asset.name)
    order_expr = desc(col) if sort_dir.lower() == "desc" else asc(col)

    items = list(
        db.scalars(
            stmt.order_by(order_expr, Asset.id.asc())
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
        "sort_by": sort_by if sort_by in SORTABLE_COLUMNS else "name",
        "sort_dir": "desc" if sort_dir.lower() == "desc" else "asc",
    }


def get_asset_by_id(db: Session, asset_id: int) -> Asset:
    """Fetch a single Asset with location, services, incidents, and maintenance windows."""
    asset = db.scalar(
        select(Asset)
        .options(
            selectinload(Asset.location),
            selectinload(Asset.services),
            selectinload(Asset.incidents),
            selectinload(Asset.maintenance_windows),
        )
        .where(Asset.id == asset_id)
    )
    if asset is None:
        raise NotFoundError(f"Asset #{asset_id} not found.")
    return asset


def _validate_positive_optional(value: int | None, field: str, maximum: int) -> int | None:
    """Validate optional positive integer capacity specs."""
    if value is None:
        return None
    if value < 0 or value > maximum:
        raise ValidationError(f"{field} must be between 0 and {maximum}.", field=field)
    return value


def create_asset(
    db: Session,
    *,
    name: str,
    asset_type: str,
    hostname: str,
    ip_address: str | None = None,
    operating_system: str | None = None,
    status: str = "active",
    location_id: int | None = None,
    asset_tag: str | None = None,
    cpu_cores: int | None = None,
    memory_gb: int | None = None,
    storage_gb: int | None = None,
    serial_number: str | None = None,
    description: str | None = None,
    actor: User | None,
    client_ip: str | None = None,
) -> Asset:
    """Create an infrastructure asset with full field validation and audit logging."""
    clean_name = name.strip()
    clean_hostname = hostname.strip()
    if not clean_name or len(clean_name) > 120:
        raise ValidationError("Asset name must be between 1 and 120 characters.", field="name")
    if not clean_hostname or len(clean_hostname) > 255:
        raise ValidationError("Hostname must be between 1 and 255 characters.", field="hostname")
    if asset_type not in VALID_ASSET_TYPES:
        raise ValidationError(
            f"Asset type must be one of: {', '.join(ASSET_TYPES)}.",
            field="asset_type",
        )
    if status not in VALID_ASSET_STATUSES:
        raise ValidationError(
            f"Status must be one of: {', '.join(ASSET_STATUSES)}.",
            field="status",
        )

    clean_ip = validate_ip_address(ip_address)
    clean_tag = asset_tag.strip().upper() if asset_tag and asset_tag.strip() else None
    if clean_tag:
        if len(clean_tag) > 64:
            raise ValidationError("Asset tag must be 64 characters or fewer.", field="asset_tag")
        dup = db.scalar(select(Asset).where(func.upper(Asset.asset_tag) == clean_tag))
        if dup is not None:
            raise ConflictError(f"Asset tag '{clean_tag}' already exists.")

    if location_id is not None and db.get(Location, location_id) is None:
        raise ValidationError(f"Location #{location_id} does not exist.", field="location_id")

    asset = Asset(
        name=clean_name,
        asset_tag=clean_tag,
        asset_type=asset_type,
        hostname=clean_hostname,
        ip_address=clean_ip,
        operating_system=operating_system.strip()[:120] if operating_system and operating_system.strip() else None,
        status=status,
        location_id=location_id,
        cpu_cores=_validate_positive_optional(cpu_cores, "cpu_cores", 4096),
        memory_gb=_validate_positive_optional(memory_gb, "memory_gb", 65536),
        storage_gb=_validate_positive_optional(storage_gb, "storage_gb", 10_000_000),
        serial_number=serial_number.strip()[:120] if serial_number and serial_number.strip() else None,
        description=description.strip() if description and description.strip() else None,
    )
    db.add(asset)
    db.flush()

    record_activity(
        db,
        actor=actor,
        action="asset.created",
        resource_type="asset",
        resource_id=asset.id,
        resource_name=asset.name,
        summary=f"Registered {asset.asset_type.replace('_', ' ')} '{asset.name}' ({asset.hostname})",
        details={
            "asset_type": asset.asset_type,
            "hostname": asset.hostname,
            "ip_address": asset.ip_address,
            "status": asset.status,
            "location_id": asset.location_id,
        },
        ip_address=client_ip,
    )
    db.commit()
    return get_asset_by_id(db, asset.id)


def update_asset(
    db: Session,
    asset_id: int,
    *,
    name: str | None = None,
    asset_type: str | None = None,
    hostname: str | None = None,
    ip_address: str | None = ...,  # type: ignore[assignment]
    operating_system: str | None = ...,  # type: ignore[assignment]
    status: str | None = None,
    location_id: int | None = ...,  # type: ignore[assignment]
    asset_tag: str | None = ...,  # type: ignore[assignment]
    cpu_cores: int | None = ...,  # type: ignore[assignment]
    memory_gb: int | None = ...,  # type: ignore[assignment]
    storage_gb: int | None = ...,  # type: ignore[assignment]
    serial_number: str | None = ...,  # type: ignore[assignment]
    description: str | None = ...,  # type: ignore[assignment]
    actor: User | None,
    client_ip: str | None = None,
) -> Asset:
    """Update an existing infrastructure asset and audit all changed fields."""
    asset = get_asset_by_id(db, asset_id)
    changes: dict[str, Any] = {}

    if name is not None:
        clean_name = name.strip()
        if not clean_name or len(clean_name) > 120:
            raise ValidationError("Asset name must be between 1 and 120 characters.", field="name")
        if clean_name != asset.name:
            changes["name"] = {"old": asset.name, "new": clean_name}
            asset.name = clean_name

    if asset_type is not None:
        if asset_type not in VALID_ASSET_TYPES:
            raise ValidationError(f"Asset type must be one of: {', '.join(ASSET_TYPES)}.", field="asset_type")
        if asset_type != asset.asset_type:
            changes["asset_type"] = {"old": asset.asset_type, "new": asset_type}
            asset.asset_type = asset_type

    if hostname is not None:
        clean_host = hostname.strip()
        if not clean_host or len(clean_host) > 255:
            raise ValidationError("Hostname must be between 1 and 255 characters.", field="hostname")
        if clean_host != asset.hostname:
            changes["hostname"] = {"old": asset.hostname, "new": clean_host}
            asset.hostname = clean_host

    if ip_address is not ...:
        clean_ip = validate_ip_address(ip_address)
        if clean_ip != asset.ip_address:
            changes["ip_address"] = {"old": asset.ip_address, "new": clean_ip}
            asset.ip_address = clean_ip

    if operating_system is not ...:
        clean_os = operating_system.strip()[:120] if isinstance(operating_system, str) and operating_system.strip() else None
        if clean_os != asset.operating_system:
            changes["operating_system"] = {"old": asset.operating_system, "new": clean_os}
            asset.operating_system = clean_os

    if status is not None:
        if status not in VALID_ASSET_STATUSES:
            raise ValidationError(f"Status must be one of: {', '.join(ASSET_STATUSES)}.", field="status")
        if status != asset.status:
            changes["status"] = {"old": asset.status, "new": status}
            asset.status = status

    if location_id is not ...:
        if location_id is not None and db.get(Location, location_id) is None:
            raise ValidationError(f"Location #{location_id} does not exist.", field="location_id")
        if location_id != asset.location_id:
            changes["location_id"] = {"old": asset.location_id, "new": location_id}
            asset.location_id = location_id

    if asset_tag is not ...:
        clean_tag = asset_tag.strip().upper() if isinstance(asset_tag, str) and asset_tag.strip() else None
        if clean_tag != asset.asset_tag:
            if clean_tag:
                dup = db.scalar(
                    select(Asset).where(func.upper(Asset.asset_tag) == clean_tag, Asset.id != asset.id)
                )
                if dup is not None:
                    raise ConflictError(f"Asset tag '{clean_tag}' already exists.")
            changes["asset_tag"] = {"old": asset.asset_tag, "new": clean_tag}
            asset.asset_tag = clean_tag

    if cpu_cores is not ...:
        val = _validate_positive_optional(cpu_cores, "cpu_cores", 4096)
        if val != asset.cpu_cores:
            changes["cpu_cores"] = val
            asset.cpu_cores = val

    if memory_gb is not ...:
        val = _validate_positive_optional(memory_gb, "memory_gb", 65536)
        if val != asset.memory_gb:
            changes["memory_gb"] = val
            asset.memory_gb = val

    if storage_gb is not ...:
        val = _validate_positive_optional(storage_gb, "storage_gb", 10_000_000)
        if val != asset.storage_gb:
            changes["storage_gb"] = val
            asset.storage_gb = val

    if serial_number is not ...:
        val_sn = serial_number.strip()[:120] if isinstance(serial_number, str) and serial_number.strip() else None
        if val_sn != asset.serial_number:
            changes["serial_number"] = val_sn
            asset.serial_number = val_sn

    if description is not ...:
        val_desc = description.strip() if isinstance(description, str) and description.strip() else None
        if val_desc != asset.description:
            changes["description"] = "updated"
            asset.description = val_desc

    if changes:
        record_activity(
            db,
            actor=actor,
            action="asset.updated",
            resource_type="asset",
            resource_id=asset.id,
            resource_name=asset.name,
            summary=f"Updated asset '{asset.name}' ({', '.join(sorted(changes.keys()))})",
            details=changes,
            ip_address=client_ip,
        )
        db.commit()

    return get_asset_by_id(db, asset.id)


def delete_asset(
    db: Session,
    asset_id: int,
    *,
    actor: User | None,
    client_ip: str | None = None,
) -> None:
    """Delete an infrastructure asset and log the removal."""
    asset = get_asset_by_id(db, asset_id)
    name = asset.name
    hostname = asset.hostname
    db.delete(asset)
    record_activity(
        db,
        actor=actor,
        action="asset.deleted",
        resource_type="asset",
        resource_id=asset_id,
        resource_name=name,
        summary=f"Deleted asset '{name}' ({hostname})",
        ip_address=client_ip,
    )
    db.commit()
