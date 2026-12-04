"""Cryptographic password hashing, token digests, and safe input validators."""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import secrets
from urllib.parse import urlparse

from app.config import get_settings
from app.core.exceptions import ValidationError

_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_SCRYPT_MAXMEM = 64 * 1024 * 1024
_MAX_PASSWORD_BYTES = 1024

# Common weak/breached passphrases rejected per NIST SP 800-63B-4 guidance
_COMMON_WEAK_PASSWORDS = frozenset(
    {
        "password1234",
        "password12345",
        "password123456",
        "123456789012",
        "123456789012345",
        "qwertyuiop123",
        "administrator",
        "labledger1234",
        "changeme1234",
        "letmein123456",
        "welcome123456",
        "admin12345678",
    }
)


def validate_password_policy(
    password: str,
    *,
    username: str | None = None,
    email: str | None = None,
    min_length: int | None = None,
) -> None:
    """Validate password length, size ceiling, and basic breached/contextual checks."""
    effective_min = min_length if min_length is not None else max(8, get_settings().MIN_PASSWORD_LENGTH)
    if not isinstance(password, str) or len(password) < effective_min:
        raise ValidationError(
            f"Password must be at least {effective_min} characters long.",
            field="password",
        )
    if len(password.encode("utf-8")) > _MAX_PASSWORD_BYTES:
        raise ValidationError(
            f"Password must not exceed {_MAX_PASSWORD_BYTES} bytes.",
            field="password",
        )
    normalized = password.strip().lower()
    if normalized in _COMMON_WEAK_PASSWORDS:
        raise ValidationError(
            "Password is too common. Choose a stronger passphrase.",
            field="password",
        )
    if username and len(username) >= 3 and username.lower() in normalized:
        raise ValidationError(
            "Password must not contain your username.",
            field="password",
        )
    if email:
        local_part = email.split("@", 1)[0].lower()
        if len(local_part) >= 4 and local_part in normalized:
            raise ValidationError(
                "Password must not contain your email address.",
                field="password",
            )


def hash_password(password: str) -> str:
    """Hash a password with memory-hard scrypt and a 128-bit random salt."""
    raw = password.encode("utf-8")
    if len(raw) > _MAX_PASSWORD_BYTES:
        raise ValidationError(f"Password must not exceed {_MAX_PASSWORD_BYTES} bytes.", field="password")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        raw,
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        maxmem=_SCRYPT_MAXMEM,
        dklen=_SCRYPT_DKLEN,
    )
    salt_b64 = base64.urlsafe_b64encode(salt).decode("ascii")
    digest_b64 = base64.urlsafe_b64encode(digest).decode("ascii")
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt_b64}${digest_b64}"


def verify_password(stored_hash: str | None, candidate: str | None) -> bool:
    """Verify a candidate password against a stored scrypt hash in constant time."""
    if not stored_hash or not candidate:
        return False
    raw = candidate.encode("utf-8")
    if len(raw) > _MAX_PASSWORD_BYTES:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n = int(parts[1])
        r = int(parts[2])
        p = int(parts[3])
        salt = base64.urlsafe_b64decode(parts[4].encode("ascii"))
        expected = base64.urlsafe_b64decode(parts[5].encode("ascii"))
        if n < 1024 or r < 1 or p < 1 or len(salt) < 8 or len(expected) < 16:
            return False
        derived = hashlib.scrypt(
            raw,
            salt=salt,
            n=n,
            r=r,
            p=p,
            maxmem=_SCRYPT_MAXMEM,
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(derived, expected)


def generate_token(nbytes: int = 32) -> str:
    """Generate a cryptographically secure URL-safe token."""
    return secrets.token_urlsafe(nbytes)


def hash_token(raw_token: str) -> str:
    """Compute a keyed HMAC-SHA256 hex digest for server-side token storage."""
    secret = get_settings().signing_secret()
    return hmac.new(secret, raw_token.encode("utf-8"), hashlib.sha256).hexdigest()


def constant_time_equals(left: str | None, right: str | None) -> bool:
    """Fail-closed, constant-time string comparison."""
    if not left or not right:
        return False
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def validate_ip_address(value: str | None) -> str | None:
    """Validate and normalize an IPv4 or IPv6 address (or optional CIDR)."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        if "/" in cleaned:
            return str(ipaddress.ip_interface(cleaned))
        return str(ipaddress.ip_address(cleaned))
    except ValueError as exc:
        raise ValidationError(
            "Enter a valid IPv4 or IPv6 address (e.g. 10.0.1.25 or 2001:db8::1).",
            field="ip_address",
        ) from exc


def validate_safe_url(value: str | None) -> str | None:
    """Validate that an optional URL uses only http or https schemes."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValidationError(
            "URL must start with http:// or https:// and include a valid host.",
            field="url",
        )
    return cleaned
