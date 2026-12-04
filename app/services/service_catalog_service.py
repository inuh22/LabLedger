"""Transport-agnostic domain service for hosted applications/services and their dependencies."""

from __future__ import annotations

import re
from math import ceil
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.security import validate_safe_url
from app.models.asset import Asset
from app.models.service import Service, service_dependencies
from app.models.user import User
from app.services.activity_service import record_activity

SERVICE_ENVIRONMENTS = ("production", "staging", "development", "testing", "lab")
VALID_ENVIRONMENTS = set(SERVICE_ENVIRONMENTS)

SERVICE_STATUSES = ("operational", "degraded", "outage", "maintenance", "retired")
VALID_STATUSES = set(SERVICE_STATUSES)

MAX_PAGE_SIZE = 100


def _slugify(name: str) -> str:
    """Generate a URL-safe slug from a service name."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug[:120] or "service"


def list_all_services(db: Session) -> list[Service]:
    """Return every service ordered by name (for dependency/incident/maintenance selectors)."""
    return list(db.scalars(select(Service).order_by(Service.name.asc())))


def list_services(
    db: Session,
    *,
    q: str | None = None,
    environment: str | None = None,
    status: str | None = None,
    asset_id: int | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    """Return paginated hosted services with host assets and dependency relations."""
    safe_page = max(1, page)
    safe_size = max(1, min(page_size, MAX_PAGE_SIZE))

    stmt = select(Service).options(
        selectinload(Service.owner),
        selectinload(Service.assets),
        selectinload(Service.dependencies),
    )
    count_stmt = select(func.count(Service.id))

    if q:
        pattern = f"%{q.strip()}%"
        cond = or_(
            Service.name.ilike(pattern),
            Service.slug.ilike(pattern),
            Service.description.ilike(pattern),
            Service.url.ilike(pattern),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    if environment and environment in VALID_ENVIRONMENTS:
        stmt = stmt.where(Service.environment == environment)
        count_stmt = count_stmt.where(Service.environment == environment)

    if status and status in VALID_STATUSES:
        stmt = stmt.where(Service.status == status)
        count_stmt = count_stmt.where(Service.status == status)

    if asset_id is not None:
        stmt = stmt.where(Service.assets.any(Asset.id == asset_id))
        count_stmt = count_stmt.where(Service.assets.any(Asset.id == asset_id))

    total = int(db.scalar(count_stmt) or 0)
    total_pages = max(1, ceil(total / safe_size)) if total > 0 else 1
    if safe_page > total_pages:
        safe_page = total_pages

    items = list(
        db.scalars(
            stmt.order_by(Service.name.asc(), Service.id.asc())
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


def get_service_by_id(db: Session, service_id: int) -> Service:
    """Fetch a single Service with full relationships or raise NotFoundError."""
    svc = db.scalar(
        select(Service)
        .options(
            selectinload(Service.owner),
            selectinload(Service.assets),
            selectinload(Service.dependencies),
            selectinload(Service.dependents),
            selectinload(Service.incidents),
            selectinload(Service.maintenance_windows),
        )
        .where(Service.id == service_id)
    )
    if svc is None:
        raise NotFoundError(f"Service #{service_id} not found.")
    return svc


def _resolve_assets(db: Session, asset_ids: list[int]) -> list[Asset]:
    """Validate and fetch Asset rows for a list of IDs."""
    unique_ids = sorted(set(asset_ids))
    if not unique_ids:
        return []
    assets = list(db.scalars(select(Asset).where(Asset.id.in_(unique_ids))))
    found_ids = {a.id for a in assets}
    missing = [aid for aid in unique_ids if aid not in found_ids]
    if missing:
        raise ValidationError(f"Unknown asset IDs: {missing}.", field="asset_ids")
    return assets


def _resolve_dependencies(
    db: Session, service_id: int | None, dependency_ids: list[int]
) -> list[Service]:
    """Validate dependency service IDs and block self-dependencies and cycles."""
    unique_ids = sorted(set(dependency_ids))
    if not unique_ids:
        return []
    if service_id is not None and service_id in unique_ids:
        raise ConflictError("A service cannot depend on itself.")

    deps = list(db.scalars(select(Service).where(Service.id.in_(unique_ids))))
    found_ids = {d.id for d in deps}
    missing = [sid for sid in unique_ids if sid not in found_ids]
    if missing:
        raise ValidationError(f"Unknown dependency service IDs: {missing}.", field="dependency_ids")

    # Detect transitive dependency cycles when updating an existing service.
    if service_id is not None:
        edges: dict[int, set[int]] = {}
        for src, dst in db.execute(select(service_dependencies.c.service_id, service_dependencies.c.depends_on_id)).all():
            edges.setdefault(src, set()).add(dst)
        edges[service_id] = set(unique_ids)

        stack = list(unique_ids)
        visited: set[int] = set()
        while stack:
            node = stack.pop()
            if node == service_id:
                raise ConflictError("Circular service dependency detected.")
            if node in visited:
                continue
            visited.add(node)
            stack.extend(edges.get(node, ()))

    return deps


def create_service(
    db: Session,
    *,
    name: str,
    description: str | None = None,
    environment: str = "production",
    url: str | None = None,
    status: str = "operational",
    owner_id: int | None = None,
    asset_ids: list[int] | None = None,
    dependency_ids: list[int] | None = None,
    actor: User | None,
    ip_address: str | None = None,
) -> Service:
    """Create a hosted service, link assets and dependencies, and log the action."""
    clean_name = name.strip()
    if not clean_name or len(clean_name) > 120:
        raise ValidationError("Service name must be between 1 and 120 characters.", field="name")
    if environment not in VALID_ENVIRONMENTS:
        raise ValidationError(
            f"Environment must be one of: {', '.join(SERVICE_ENVIRONMENTS)}.",
            field="environment",
        )
    if status not in VALID_STATUSES:
        raise ValidationError(f"Status must be one of: {', '.join(SERVICE_STATUSES)}.", field="status")

    clean_url = validate_safe_url(url)
    slug = _slugify(clean_name)

    dup = db.scalar(
        select(Service).where(
            or_(func.lower(Service.name) == clean_name.lower(), Service.slug == slug)
        )
    )
    if dup is not None:
        raise ConflictError(f"A service named '{clean_name}' already exists.")

    if owner_id is not None and db.get(User, owner_id) is None:
        raise ValidationError(f"Owner user #{owner_id} does not exist.", field="owner_id")

    assets = _resolve_assets(db, asset_ids or [])
    dependencies = _resolve_dependencies(db, None, dependency_ids or [])

    svc = Service(
        name=clean_name,
        slug=slug,
        description=description.strip() if description and description.strip() else None,
        environment=environment,
        url=clean_url,
        status=status,
        owner_id=owner_id,
    )
    svc.assets = assets
    svc.dependencies = dependencies
    db.add(svc)
    db.flush()

    record_activity(
        db,
        actor=actor,
        action="service.created",
        resource_type="service",
        resource_id=svc.id,
        resource_name=svc.name,
        summary=f"Registered service '{svc.name}' ({svc.environment}, {len(assets)} host assets)",
        details={
            "environment": svc.environment,
            "status": svc.status,
            "asset_ids": [a.id for a in assets],
            "dependency_ids": [d.id for d in dependencies],
        },
        ip_address=ip_address,
    )
    db.commit()
    return get_service_by_id(db, svc.id)


def update_service(
    db: Session,
    service_id: int,
    *,
    name: str | None = None,
    description: str | None = ...,  # type: ignore[assignment]
    environment: str | None = None,
    url: str | None = ...,  # type: ignore[assignment]
    status: str | None = None,
    owner_id: int | None = ...,  # type: ignore[assignment]
    asset_ids: list[int] | None = None,
    dependency_ids: list[int] | None = None,
    actor: User | None,
    ip_address: str | None = None,
) -> Service:
    """Update a service, its host assets, and its service dependencies."""
    svc = get_service_by_id(db, service_id)
    changes: dict[str, Any] = {}

    if name is not None:
        clean_name = name.strip()
        if not clean_name or len(clean_name) > 120:
            raise ValidationError("Service name must be between 1 and 120 characters.", field="name")
        if clean_name != svc.name:
            slug = _slugify(clean_name)
            dup = db.scalar(
                select(Service).where(
                    or_(func.lower(Service.name) == clean_name.lower(), Service.slug == slug),
                    Service.id != svc.id,
                )
            )
            if dup is not None:
                raise ConflictError(f"A service named '{clean_name}' already exists.")
            changes["name"] = {"old": svc.name, "new": clean_name}
            svc.name = clean_name
            svc.slug = slug

    if environment is not None:
        if environment not in VALID_ENVIRONMENTS:
            raise ValidationError(
                f"Environment must be one of: {', '.join(SERVICE_ENVIRONMENTS)}.",
                field="environment",
            )
        if environment != svc.environment:
            changes["environment"] = {"old": svc.environment, "new": environment}
            svc.environment = environment

    if status is not None:
        if status not in VALID_STATUSES:
            raise ValidationError(f"Status must be one of: {', '.join(SERVICE_STATUSES)}.", field="status")
        if status != svc.status:
            changes["status"] = {"old": svc.status, "new": status}
            svc.status = status

    if url is not ...:
        clean_url = validate_safe_url(url)
        if clean_url != svc.url:
            changes["url"] = clean_url
            svc.url = clean_url

    if owner_id is not ...:
        if owner_id is not None and db.get(User, owner_id) is None:
            raise ValidationError(f"Owner user #{owner_id} does not exist.", field="owner_id")
        if owner_id != svc.owner_id:
            changes["owner_id"] = owner_id
            svc.owner_id = owner_id

    if description is not ...:
        clean_desc = description.strip() if isinstance(description, str) and description.strip() else None
        if clean_desc != svc.description:
            changes["description"] = "updated"
            svc.description = clean_desc

    if asset_ids is not None:
        assets = _resolve_assets(db, asset_ids)
        old_ids = sorted(a.id for a in svc.assets)
        new_ids = sorted(a.id for a in assets)
        if old_ids != new_ids:
            changes["asset_ids"] = {"old": old_ids, "new": new_ids}
            svc.assets = assets

    if dependency_ids is not None:
        deps = _resolve_dependencies(db, svc.id, dependency_ids)
        old_dep_ids = sorted(d.id for d in svc.dependencies)
        new_dep_ids = sorted(d.id for d in deps)
        if old_dep_ids != new_dep_ids:
            changes["dependency_ids"] = {"old": old_dep_ids, "new": new_dep_ids}
            svc.dependencies = deps

    if changes:
        record_activity(
            db,
            actor=actor,
            action="service.updated",
            resource_type="service",
            resource_id=svc.id,
            resource_name=svc.name,
            summary=f"Updated service '{svc.name}' ({', '.join(sorted(changes.keys()))})",
            details=changes,
            ip_address=ip_address,
        )
        db.commit()

    return get_service_by_id(db, svc.id)


def delete_service(
    db: Session,
    service_id: int,
    *,
    actor: User | None,
    ip_address: str | None = None,
) -> None:
    """Delete a hosted service and audit the removal."""
    svc = get_service_by_id(db, service_id)
    name = svc.name
    db.delete(svc)
    record_activity(
        db,
        actor=actor,
        action="service.deleted",
        resource_type="service",
        resource_id=service_id,
        resource_name=name,
        summary=f"Deleted service '{name}'",
        ip_address=ip_address,
    )
    db.commit()
