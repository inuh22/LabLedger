"""Authentication, server-side session lifecycle, and personal API token service."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.exceptions import AuthenticationError, AuthorizationError, ConflictError, NotFoundError, ValidationError
from app.core.permissions import UserRole
from app.core.security import (
    generate_token,
    hash_password,
    hash_token,
    validate_password_policy,
    verify_password,
)
from app.models.api_token import ApiToken
from app.models.session import UserSession
from app.models.user import User
from app.services.activity_service import record_activity
from app.services.setting_service import get_setting_value

USERNAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{2,63}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Pre-computed dummy scrypt hash to equalize login timing when a username does not exist
_DUMMY_HASH = hash_password("dummy-timing-equalization-passphrase-never-used")


def _ensure_utc(dt: datetime | None) -> datetime | None:
    """Attach UTC tzinfo when SQLite returns naive datetimes."""
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def validate_username_and_email(username: str, email: str) -> tuple[str, str]:
    """Validate and normalize username and email fields."""
    clean_username = username.strip()
    clean_email = email.strip().lower()
    if not USERNAME_RE.match(clean_username):
        raise ValidationError(
            "Username must be 3-64 characters using letters, numbers, '.', '_', or '-'.",
            field="username",
        )
    if not EMAIL_RE.match(clean_email) or len(clean_email) > 255:
        raise ValidationError("Enter a valid email address.", field="email")
    return clean_username, clean_email


def register_user(
    db: Session,
    *,
    username: str,
    email: str,
    full_name: str,
    password: str,
    ip_address: str | None = None,
) -> User:
    """Register a new user; the very first user becomes admin, others follow policy."""
    clean_username, clean_email = validate_username_and_email(username, email)
    clean_name = full_name.strip()
    if not clean_name or len(clean_name) > 120:
        raise ValidationError("Full name must be between 1 and 120 characters.", field="full_name")

    total_users = int(db.scalar(select(func.count(User.id))) or 0)
    if total_users > 0 and not get_setting_value(db, "allow_self_registration", True):
        raise AuthorizationError("Self-registration is currently disabled by an administrator.")

    validate_password_policy(password, username=clean_username, email=clean_email)

    existing = db.scalar(
        select(User).where(
            or_(
                func.lower(User.username) == clean_username.lower(),
                func.lower(User.email) == clean_email,
            )
        )
    )
    if existing is not None:
        raise ConflictError("Registration could not be completed with the provided username or email.")

    if total_users == 0:
        assigned_role = UserRole.ADMIN.value
    else:
        default_role = str(get_setting_value(db, "default_registration_role", UserRole.VIEWER.value))
        assigned_role = (
            default_role
            if default_role in {UserRole.VIEWER.value, UserRole.OPERATOR.value}
            else UserRole.VIEWER.value
        )

    user = User(
        username=clean_username,
        email=clean_email,
        full_name=clean_name,
        password_hash=hash_password(password),
        role=assigned_role,
        is_active=True,
        pref_timezone=str(get_setting_value(db, "default_timezone", "UTC")),
        pref_page_size=int(get_setting_value(db, "default_page_size", 25)),
    )
    db.add(user)
    db.flush()

    record_activity(
        db,
        actor=user,
        action="user.registered",
        resource_type="user",
        resource_id=user.id,
        resource_name=user.username,
        summary=f"Registered account '{user.username}' with role '{user.role}'",
        details={"role": user.role, "bootstrap_admin": total_users == 0},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(user)
    return user


def authenticate_user(db: Session, *, identifier: str, password: str) -> User:
    """Authenticate a user by username or email using constant-time password verification."""
    cleaned = identifier.strip()
    if not cleaned or not password:
        raise AuthenticationError("Invalid username/email or password.")

    user = db.scalar(
        select(User).where(
            or_(
                func.lower(User.username) == cleaned.lower(),
                func.lower(User.email) == cleaned.lower(),
            )
        )
    )
    if user is None:
        verify_password(_DUMMY_HASH, password)
        raise AuthenticationError("Invalid username/email or password.")

    if not verify_password(user.password_hash, password):
        raise AuthenticationError("Invalid username/email or password.")

    if not user.is_active:
        raise AuthenticationError("Account is disabled. Contact an administrator.")

    return user


def create_session(
    db: Session,
    user: User,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
    previous_raw_token: str | None = None,
) -> tuple[UserSession, str]:
    """Create a fresh rotated server-side session and return `(session, raw_cookie_token)`."""
    now = datetime.now(UTC)

    # Rotate away any existing session cookie to prevent session fixation (CWE-384).
    if previous_raw_token:
        prev_hash = hash_token(previous_raw_token)
        prev = db.scalar(
            select(UserSession).where(
                UserSession.token_hash == prev_hash,
                UserSession.revoked_at.is_(None),
            )
        )
        if prev is not None:
            prev.revoked_at = now

    ttl_hours = int(
        get_setting_value(db, "session_ttl_hours", get_settings().SESSION_TTL_HOURS) or 24
    )
    ttl_hours = max(1, min(ttl_hours, 720))

    raw_token = generate_token(32)
    csrf_token = generate_token(24)

    session_obj = UserSession(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        csrf_token=csrf_token,
        ip_address=ip_address[:64] if ip_address else None,
        user_agent=user_agent[:255] if user_agent else None,
        expires_at=now + timedelta(hours=ttl_hours),
        last_seen_at=now,
    )
    user.last_login_at = now
    db.add(session_obj)

    record_activity(
        db,
        actor=user,
        action="auth.login",
        resource_type="auth",
        resource_id=user.id,
        resource_name=user.username,
        summary=f"User '{user.username}' signed in",
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(session_obj)
    return session_obj, raw_token


def resolve_session(db: Session, raw_token: str | None) -> tuple[UserSession, User] | None:
    """Validate a raw session cookie token and return `(session, user)` when active."""
    if not raw_token:
        return None
    token_digest = hash_token(raw_token)
    session_obj = db.scalar(
        select(UserSession).where(
            UserSession.token_hash == token_digest,
            UserSession.revoked_at.is_(None),
        )
    )
    if session_obj is None:
        return None

    now = datetime.now(UTC)
    expires_at = _ensure_utc(session_obj.expires_at)
    if expires_at is None or expires_at <= now:
        session_obj.revoked_at = now
        db.commit()
        return None

    user = db.get(User, session_obj.user_id)
    if user is None or not user.is_active:
        session_obj.revoked_at = now
        db.commit()
        return None

    last_seen = _ensure_utc(session_obj.last_seen_at)
    if last_seen is None or (now - last_seen) >= timedelta(minutes=5):
        session_obj.last_seen_at = now
        db.commit()

    return session_obj, user


def revoke_session(
    db: Session,
    raw_token: str | None,
    *,
    actor: User | None = None,
    ip_address: str | None = None,
) -> bool:
    """Revoke an active session by its raw cookie token."""
    if not raw_token:
        return False
    token_digest = hash_token(raw_token)
    stmt = select(UserSession).where(
        UserSession.token_hash == token_digest,
        UserSession.revoked_at.is_(None),
    )
    if actor is not None:
        stmt = stmt.where(UserSession.user_id == actor.id)
    session_obj = db.scalar(stmt)
    if session_obj is None:
        return False

    session_obj.revoked_at = datetime.now(UTC)
    user = actor or db.get(User, session_obj.user_id)
    if user is not None:
        record_activity(
            db,
            actor=user,
            action="auth.logout",
            resource_type="auth",
            resource_id=user.id,
            resource_name=user.username,
            summary=f"User '{user.username}' signed out",
            ip_address=ip_address,
        )
    db.commit()
    return True


def revoke_all_user_sessions(db: Session, user_id: int) -> int:
    """Revoke every active session belonging to `user_id`."""
    now = datetime.now(UTC)
    sessions = list(
        db.scalars(
            select(UserSession).where(
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
            )
        )
    )
    for item in sessions:
        item.revoked_at = now
    return len(sessions)


def create_api_token(
    db: Session,
    user: User,
    *,
    name: str,
    expires_days: int | None = None,
    ip_address: str | None = None,
) -> tuple[ApiToken, str]:
    """Mint a personal API bearer token and store only its HMAC-SHA256 digest."""
    clean_name = name.strip()
    if not clean_name or len(clean_name) > 100:
        raise ValidationError("Token name must be between 1 and 100 characters.", field="name")
    if expires_days is not None and not (1 <= expires_days <= 365):
        raise ValidationError("Token expiration must be between 1 and 365 days.", field="expires_days")

    raw_token = f"ll_{generate_token(32)}"
    now = datetime.now(UTC)
    expires_at = now + timedelta(days=expires_days) if expires_days else None

    token_row = ApiToken(
        user_id=user.id,
        name=clean_name,
        token_prefix=raw_token[:10],
        token_hash=hash_token(raw_token),
        expires_at=expires_at,
    )
    db.add(token_row)
    db.flush()

    record_activity(
        db,
        actor=user,
        action="auth.token_created",
        resource_type="auth",
        resource_id=token_row.id,
        resource_name=clean_name,
        summary=f"Created personal API token '{clean_name}'",
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(token_row)
    return token_row, raw_token


def list_api_tokens(db: Session, user_id: int) -> list[ApiToken]:
    """List active and revoked personal API tokens belonging to a user."""
    return list(
        db.scalars(
            select(ApiToken)
            .where(ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None))
            .order_by(ApiToken.created_at.desc())
        )
    )


def revoke_api_token(
    db: Session,
    token_id: int,
    *,
    user: User,
    ip_address: str | None = None,
) -> None:
    """Revoke a personal API token owned by `user` (or any token for admins)."""
    token_row = db.get(ApiToken, token_id)
    if token_row is None or token_row.revoked_at is not None:
        raise NotFoundError("API token not found.")
    if token_row.user_id != user.id and user.role != UserRole.ADMIN.value:
        raise AuthorizationError("You do not have permission to revoke this API token.")

    token_row.revoked_at = datetime.now(UTC)
    record_activity(
        db,
        actor=user,
        action="auth.token_revoked",
        resource_type="auth",
        resource_id=token_row.id,
        resource_name=token_row.name,
        summary=f"Revoked API token '{token_row.name}'",
        ip_address=ip_address,
    )
    db.commit()


def resolve_api_token(db: Session, raw_token: str | None) -> User | None:
    """Validate a raw Bearer API token and return its active owner User."""
    if not raw_token or not raw_token.startswith("ll_"):
        return None
    digest = hash_token(raw_token)
    token_row = db.scalar(
        select(ApiToken).where(
            ApiToken.token_hash == digest,
            ApiToken.revoked_at.is_(None),
        )
    )
    if token_row is None:
        return None
    now = datetime.now(UTC)
    expires_at = _ensure_utc(token_row.expires_at)
    if expires_at is not None and expires_at <= now:
        return None
    user = db.get(User, token_row.user_id)
    if user is None or not user.is_active:
        return None
    token_row.last_used_at = now
    db.commit()
    return user
