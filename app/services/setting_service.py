"""Persistent application configuration settings service."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ValidationError
from app.core.permissions import UserRole
from app.models.setting import AppSetting
from app.models.user import User
from app.services.activity_service import record_activity

DEFAULT_SETTINGS: tuple[dict[str, str], ...] = (
    {
        "key": "site_name",
        "value": "LabLedger",
        "value_type": "str",
        "category": "general",
        "label": "Application Name",
        "description": "Display name shown in the navigation bar and page titles.",
    },
    {
        "key": "organization_name",
        "value": "Infrastructure Operations",
        "value_type": "str",
        "category": "general",
        "label": "Organization / Lab Name",
        "description": "Organization or homelab identifier shown across the console.",
    },
    {
        "key": "default_timezone",
        "value": "UTC",
        "value_type": "str",
        "category": "general",
        "label": "Default Timezone",
        "description": "IANA timezone used for timestamps when a user has not customized theirs.",
    },
    {
        "key": "default_page_size",
        "value": "25",
        "value_type": "int",
        "category": "general",
        "label": "Default Table Page Size",
        "description": "Default number of rows per page in inventory and operational tables (10-100).",
    },
    {
        "key": "allow_self_registration",
        "value": "true",
        "value_type": "bool",
        "category": "security",
        "label": "Allow Self-Registration",
        "description": "Allow new users to create accounts via /register (first user always becomes admin).",
    },
    {
        "key": "default_registration_role",
        "value": "viewer",
        "value_type": "str",
        "category": "security",
        "label": "Default Self-Registration Role",
        "description": "Role assigned to newly self-registered users (viewer or operator).",
    },
    {
        "key": "session_ttl_hours",
        "value": "24",
        "value_type": "int",
        "category": "security",
        "label": "Session Lifetime (Hours)",
        "description": "How long authenticated web sessions remain valid before requiring sign-in (1-720).",
    },
    {
        "key": "maintenance_conflict_check",
        "value": "true",
        "value_type": "bool",
        "category": "operations",
        "label": "Enforce Maintenance Conflict Detection",
        "description": "Reject overlapping maintenance windows targeting the same asset or service.",
    },
)

DEFAULT_BY_KEY: dict[str, dict[str, str]] = {item["key"]: item for item in DEFAULT_SETTINGS}


def _coerce_value(raw: str, value_type: str) -> Any:
    """Convert stored string value to its typed Python representation."""
    if value_type == "bool":
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    if value_type == "int":
        try:
            return int(raw)
        except ValueError:
            return 0
    return raw


def ensure_default_settings(db: Session) -> None:
    """Idempotently ensure all default AppSetting rows exist in the database."""
    existing_keys = set(db.scalars(select(AppSetting.key)))
    added = False
    for spec in DEFAULT_SETTINGS:
        if spec["key"] not in existing_keys:
            db.add(AppSetting(**spec))
            added = True
    if added:
        db.commit()


def list_settings(db: Session) -> list[AppSetting]:
    """Return all application settings ordered by category and key."""
    ensure_default_settings(db)
    return list(
        db.scalars(select(AppSetting).order_by(AppSetting.category.asc(), AppSetting.key.asc()))
    )


def get_settings_map(db: Session) -> dict[str, Any]:
    """Return a dict mapping every setting key to its typed Python value."""
    rows = list_settings(db)
    return {row.key: _coerce_value(row.value, row.value_type) for row in rows}


def get_setting_value(db: Session, key: str, default: Any = None) -> Any:
    """Fetch a single typed application setting value."""
    row = db.scalar(select(AppSetting).where(AppSetting.key == key))
    if row is None:
        spec = DEFAULT_BY_KEY.get(key)
        if spec is not None:
            return _coerce_value(spec["value"], spec["value_type"])
        return default
    return _coerce_value(row.value, row.value_type)


def _validate_setting_update(key: str, raw_value: Any) -> str:
    """Validate and normalize a setting update value to its canonical string storage format."""
    spec = DEFAULT_BY_KEY.get(key)
    if spec is None:
        raise ValidationError(f"Unknown setting key '{key}'.", field=key)

    vtype = spec["value_type"]
    if vtype == "bool":
        if isinstance(raw_value, bool):
            return "true" if raw_value else "false"
        normalized = str(raw_value).strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return "true"
        if normalized in {"0", "false", "no", "off", ""}:
            return "false"
        raise ValidationError(f"Setting '{key}' must be a boolean.", field=key)

    if vtype == "int":
        try:
            num = int(str(raw_value).strip())
        except ValueError as exc:
            raise ValidationError(f"Setting '{key}' must be an integer.", field=key) from exc
        if key == "default_page_size" and not (10 <= num <= 100):
            raise ValidationError("Default page size must be between 10 and 100.", field=key)
        if key == "session_ttl_hours" and not (1 <= num <= 720):
            raise ValidationError("Session lifetime must be between 1 and 720 hours.", field=key)
        return str(num)

    text = str(raw_value).strip()
    if key == "site_name" and (not text or len(text) > 80):
        raise ValidationError("Application name must be between 1 and 80 characters.", field=key)
    if key == "organization_name" and len(text) > 120:
        raise ValidationError("Organization name must be 120 characters or fewer.", field=key)
    if key == "default_registration_role" and text not in {UserRole.VIEWER, UserRole.OPERATOR}:
        raise ValidationError(
            "Default registration role must be 'viewer' or 'operator'.",
            field=key,
        )
    if key == "default_timezone":
        try:
            ZoneInfo(text)
        except ZoneInfoNotFoundError as exc:
            raise ValidationError(f"Invalid IANA timezone '{text}'.", field=key) from exc
    return text


def update_settings(
    db: Session,
    updates: dict[str, Any],
    *,
    actor: User | None,
    ip_address: str | None = None,
) -> list[AppSetting]:
    """Validate, persist, and audit updates to global application settings."""
    ensure_default_settings(db)
    rows = {row.key: row for row in db.scalars(select(AppSetting))}
    changes: dict[str, dict[str, str]] = {}

    for key, raw_value in updates.items():
        if key not in rows:
            raise ValidationError(f"Unknown setting key '{key}'.", field=key)
        canonical = _validate_setting_update(key, raw_value)
        row = rows[key]
        if row.value != canonical:
            changes[key] = {"old": row.value, "new": canonical}
            row.value = canonical
            row.updated_by_id = actor.id if actor else None
            row.updated_at = datetime.now(UTC)

    if changes:
        record_activity(
            db,
            actor=actor,
            action="settings.updated",
            resource_type="settings",
            resource_name="application",
            summary=f"Updated application settings ({', '.join(sorted(changes.keys()))})",
            details={"changes": changes},
            ip_address=ip_address,
        )
        db.commit()

    return list_settings(db)
