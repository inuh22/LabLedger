"""Role-based access control (RBAC) roles and permission matrix."""

from __future__ import annotations

from enum import StrEnum

from app.core.exceptions import AuthorizationError


class UserRole(StrEnum):
    """Supported application user roles."""

    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"


ROLE_LABELS: dict[str, str] = {
    UserRole.ADMIN: "Administrator",
    UserRole.OPERATOR: "Operator",
    UserRole.VIEWER: "Viewer",
}

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    UserRole.VIEWER: frozenset(
        {
            "dashboard:read",
            "assets:read",
            "locations:read",
            "services:read",
            "incidents:read",
            "incidents:create",
            "incidents:comment",
            "maintenance:read",
            "activity:read",
            "settings:preferences",
        }
    ),
    UserRole.OPERATOR: frozenset(
        {
            "dashboard:read",
            "assets:read",
            "assets:write",
            "locations:read",
            "locations:write",
            "services:read",
            "services:write",
            "incidents:read",
            "incidents:create",
            "incidents:comment",
            "incidents:manage",
            "maintenance:read",
            "maintenance:write",
            "activity:read",
            "settings:preferences",
        }
    ),
    UserRole.ADMIN: frozenset(
        {
            "dashboard:read",
            "assets:read",
            "assets:write",
            "locations:read",
            "locations:write",
            "services:read",
            "services:write",
            "incidents:read",
            "incidents:create",
            "incidents:comment",
            "incidents:manage",
            "maintenance:read",
            "maintenance:write",
            "activity:read",
            "users:read",
            "users:manage",
            "settings:preferences",
            "settings:manage",
        }
    ),
}


def has_permission(role: str, permission: str) -> bool:
    """Return True if the given role grants the requested permission."""
    return permission in ROLE_PERMISSIONS.get(role, frozenset())


def require_permission(role: str, permission: str) -> None:
    """Raise AuthorizationError if the given role lacks the requested permission."""
    if not has_permission(role, permission):
        raise AuthorizationError(f"Permission '{permission}' is required for this action.")
