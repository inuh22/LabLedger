"""User administration and personal preference domain service."""

from __future__ import annotations

from math import ceil
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.permissions import UserRole
from app.core.security import hash_password, validate_password_policy, verify_password
from app.models.user import User
from app.services.activity_service import record_activity
from app.services.auth_service import revoke_all_user_sessions, validate_username_and_email

VALID_ROLES = {r.value for r in UserRole}
VALID_THEMES = {"dark", "light"}
MAX_PAGE_SIZE = 100


def list_users(
    db: Session,
    *,
    q: str | None = None,
    role: str | None = None,
    is_active: bool | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    """Return paginated users filtered by search query, role, and active status."""
    safe_page = max(1, page)
    safe_size = max(1, min(page_size, MAX_PAGE_SIZE))

    stmt = select(User)
    count_stmt = select(func.count(User.id))

    if q:
        pattern = f"%{q.strip()}%"
        cond = or_(
            User.username.ilike(pattern),
            User.email.ilike(pattern),
            User.full_name.ilike(pattern),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if role and role in VALID_ROLES:
        stmt = stmt.where(User.role == role)
        count_stmt = count_stmt.where(User.role == role)
    if is_active is not None:
        stmt = stmt.where(User.is_active.is_(is_active))
        count_stmt = count_stmt.where(User.is_active.is_(is_active))

    total = int(db.scalar(count_stmt) or 0)
    total_pages = max(1, ceil(total / safe_size)) if total > 0 else 1
    if safe_page > total_pages:
        safe_page = total_pages

    items = list(
        db.scalars(
            stmt.order_by(User.created_at.desc(), User.id.desc())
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


def list_assignable_operators(db: Session) -> list[User]:
    """Return active administrators and operators eligible for assignment."""
    return list(
        db.scalars(
            select(User)
            .where(
                User.is_active.is_(True),
                User.role.in_([UserRole.ADMIN.value, UserRole.OPERATOR.value]),
            )
            .order_by(User.full_name.asc())
        )
    )


def get_user_by_id(db: Session, user_id: int) -> User:
    """Return a User by primary key or raise NotFoundError."""
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError(f"User #{user_id} not found.")
    return user


def _active_admin_count(db: Session, *, exclude_user_id: int | None = None) -> int:
    """Count active administrators, optionally excluding one user ID."""
    stmt = select(func.count(User.id)).where(
        User.role == UserRole.ADMIN.value, User.is_active.is_(True)
    )
    if exclude_user_id is not None:
        stmt = stmt.where(User.id != exclude_user_id)
    return int(db.scalar(stmt) or 0)


def create_user(
    db: Session,
    *,
    username: str,
    email: str,
    full_name: str,
    password: str,
    role: str = UserRole.VIEWER.value,
    is_active: bool = True,
    actor: User | None,
    ip_address: str | None = None,
) -> User:
    """Create a user account (admin operation) with audit logging."""
    clean_username, clean_email = validate_username_and_email(username, email)
    clean_name = full_name.strip()
    if not clean_name or len(clean_name) > 120:
        raise ValidationError("Full name must be between 1 and 120 characters.", field="full_name")
    if role not in VALID_ROLES:
        raise ValidationError("Role must be admin, operator, or viewer.", field="role")
    validate_password_policy(password, username=clean_username, email=clean_email)

    duplicate = db.scalar(
        select(User).where(
            or_(
                func.lower(User.username) == clean_username.lower(),
                func.lower(User.email) == clean_email,
            )
        )
    )
    if duplicate is not None:
        raise ConflictError("A user with that username or email already exists.")

    user = User(
        username=clean_username,
        email=clean_email,
        full_name=clean_name,
        password_hash=hash_password(password),
        role=role,
        is_active=is_active,
    )
    db.add(user)
    db.flush()

    record_activity(
        db,
        actor=actor,
        action="user.created",
        resource_type="user",
        resource_id=user.id,
        resource_name=user.username,
        summary=f"Created user '{user.username}' with role '{user.role}'",
        details={"role": user.role, "is_active": user.is_active},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(user)
    return user


def update_user(
    db: Session,
    user_id: int,
    *,
    full_name: str | None = None,
    email: str | None = None,
    role: str | None = None,
    is_active: bool | None = None,
    password: str | None = None,
    actor: User,
    ip_address: str | None = None,
) -> User:
    """Update an existing user's profile, role, active status, or password."""
    user = get_user_by_id(db, user_id)
    changes: dict[str, Any] = {}

    if full_name is not None:
        cleaned = full_name.strip()
        if not cleaned or len(cleaned) > 120:
            raise ValidationError("Full name must be between 1 and 120 characters.", field="full_name")
        if cleaned != user.full_name:
            changes["full_name"] = {"old": user.full_name, "new": cleaned}
            user.full_name = cleaned

    if email is not None:
        _, clean_email = validate_username_and_email(user.username, email)
        if clean_email != user.email:
            exists = db.scalar(
                select(User).where(func.lower(User.email) == clean_email, User.id != user.id)
            )
            if exists is not None:
                raise ConflictError("Another user already uses that email address.")
            changes["email"] = {"old": user.email, "new": clean_email}
            user.email = clean_email

    if role is not None and role != user.role:
        if role not in VALID_ROLES:
            raise ValidationError("Role must be admin, operator, or viewer.", field="role")
        if user.role == UserRole.ADMIN.value and role != UserRole.ADMIN.value:
            if _active_admin_count(db, exclude_user_id=user.id) == 0:
                raise ConflictError("Cannot demote the last active administrator.")
        changes["role"] = {"old": user.role, "new": role}
        user.role = role

    if is_active is not None and is_active != user.is_active:
        if not is_active and user.role == UserRole.ADMIN.value:
            if _active_admin_count(db, exclude_user_id=user.id) == 0:
                raise ConflictError("Cannot deactivate the last active administrator.")
        changes["is_active"] = {"old": user.is_active, "new": is_active}
        user.is_active = is_active
        if not is_active:
            revoke_all_user_sessions(db, user.id)

    if password:
        validate_password_policy(password, username=user.username, email=user.email)
        user.password_hash = hash_password(password)
        changes["password_reset"] = True
        revoke_all_user_sessions(db, user.id)

    if changes:
        action = "user.role_changed" if "role" in changes else "user.updated"
        record_activity(
            db,
            actor=actor,
            action=action,
            resource_type="user",
            resource_id=user.id,
            resource_name=user.username,
            summary=f"Updated user '{user.username}' ({', '.join(sorted(changes.keys()))})",
            details=changes,
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(user)

    return user


def delete_user(
    db: Session,
    user_id: int,
    *,
    actor: User,
    ip_address: str | None = None,
) -> None:
    """Delete a user account while preventing self-deletion and losing the last admin."""
    user = get_user_by_id(db, user_id)
    if user.id == actor.id:
        raise ConflictError("You cannot delete your own active account.")
    if user.role == UserRole.ADMIN.value and _active_admin_count(db, exclude_user_id=user.id) == 0:
        raise ConflictError("Cannot delete the last active administrator.")

    username = user.username
    role = user.role
    db.delete(user)
    record_activity(
        db,
        actor=actor,
        action="user.deleted",
        resource_type="user",
        resource_id=user_id,
        resource_name=username,
        summary=f"Deleted user '{username}' (role: {role})",
        ip_address=ip_address,
    )
    db.commit()


def update_user_preferences(
    db: Session,
    user: User,
    *,
    full_name: str | None = None,
    pref_theme: str | None = None,
    pref_timezone: str | None = None,
    pref_page_size: int | None = None,
    current_password: str | None = None,
    new_password: str | None = None,
    ip_address: str | None = None,
) -> User:
    """Update the authenticated user's preferences or change their own password."""
    changes: dict[str, Any] = {}

    if full_name is not None:
        cleaned = full_name.strip()
        if not cleaned or len(cleaned) > 120:
            raise ValidationError("Full name must be between 1 and 120 characters.", field="full_name")
        if cleaned != user.full_name:
            changes["full_name"] = cleaned
            user.full_name = cleaned

    if pref_theme is not None:
        if pref_theme not in VALID_THEMES:
            raise ValidationError("Theme must be 'dark' or 'light'.", field="pref_theme")
        if pref_theme != user.pref_theme:
            changes["pref_theme"] = pref_theme
            user.pref_theme = pref_theme

    if pref_timezone is not None:
        tz_clean = pref_timezone.strip()
        try:
            ZoneInfo(tz_clean)
        except ZoneInfoNotFoundError as exc:
            raise ValidationError(f"Invalid IANA timezone '{tz_clean}'.", field="pref_timezone") from exc
        if tz_clean != user.pref_timezone:
            changes["pref_timezone"] = tz_clean
            user.pref_timezone = tz_clean

    if pref_page_size is not None:
        if not (10 <= pref_page_size <= 100):
            raise ValidationError("Page size must be between 10 and 100.", field="pref_page_size")
        if pref_page_size != user.pref_page_size:
            changes["pref_page_size"] = pref_page_size
            user.pref_page_size = pref_page_size

    if new_password:
        if not current_password or not verify_password(user.password_hash, current_password):
            raise ValidationError("Current password is incorrect.", field="current_password")
        validate_password_policy(new_password, username=user.username, email=user.email)
        user.password_hash = hash_password(new_password)
        changes["password_changed"] = True

    if changes:
        record_activity(
            db,
            actor=user,
            action="user.preferences_updated",
            resource_type="user",
            resource_id=user.id,
            resource_name=user.username,
            summary=f"Updated account preferences for '{user.username}'",
            details={k: v for k, v in changes.items() if k != "password_changed"} | (
                {"password_changed": True} if "password_changed" in changes else {}
            ),
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(user)
    return user
