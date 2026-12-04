"""Application configuration, settings, and Jinja2 template environment."""

from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter
from fastapi.templating import Jinja2Templates
from pydantic import SecretStr, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

router = APIRouter()
templates = Jinja2Templates(directory="templates")

DEFAULT_PORTS: dict[str, int] = {
    "mysql": 3306,
    "postgresql": 5432,
}

DEFAULT_DRIVERS: dict[str, str] = {
    "mysql": "pymysql",
    "postgresql": "psycopg",
}

_EPHEMERAL_FALLBACK_SECRET = secrets.token_urlsafe(48)


def _format_dt(value: datetime | None, tz_name: str = "UTC", fmt: str = "%Y-%m-%d %H:%M") -> str:
    """Format a UTC datetime for display in the requested timezone."""
    if value is None:
        return "—"
    dt = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except ZoneInfoNotFoundError:
        tz = UTC
    return dt.astimezone(tz).strftime(fmt)


def _humanize_enum(value: str | None) -> str:
    """Convert snake_case enum values to human-readable title labels."""
    if not value:
        return "—"
    special = {
        "p1": "P1 — Urgent",
        "p2": "P2 — High",
        "p3": "P3 — Normal",
        "p4": "P4 — Low",
        "admin": "Administrator",
        "operator": "Operator",
        "viewer": "Viewer",
        "datacenter": "Data Center",
        "virtual_machine": "Virtual Machine",
        "physical_server": "Physical Server",
        "storage_device": "Storage Device",
        "in_progress": "In Progress",
    }
    if value in special:
        return special[value]
    return value.replace("_", " ").title()


def _pretty_json(raw: str | None) -> str:
    """Pretty-print a JSON string safely for display."""
    if not raw:
        return ""
    try:
        parsed: Any = json.loads(raw)
        return json.dumps(parsed, indent=2, sort_keys=True)
    except (ValueError, TypeError):
        return str(raw)


templates.env.filters["format_dt"] = _format_dt
templates.env.filters["humanize"] = _humanize_enum
templates.env.filters["pretty_json"] = _pretty_json


class Settings(BaseSettings):
    """Typed environment settings for LabLedger."""

    APP_NAME: str = "LabLedger"
    APP_ENV: str = "production"
    DEBUG: bool = False

    SECRET_KEY: SecretStr = SecretStr("")
    SESSION_COOKIE_NAME: str = "labledger_session"
    SESSION_TTL_HOURS: int = 24
    MIN_PASSWORD_LENGTH: int = 12

    # Database configuration (defaults to local SQLite; configure MySQL or PostgreSQL in .env)
    DATABASE_URL: SecretStr | None = None
    DB_CONNECTION: Literal["sqlite", "mysql", "postgresql", "postgres"] = "sqlite"
    DB_DRIVER: str | None = None
    DB_HOST: str = "localhost"
    DB_PORT: int | None = None
    DB_USER: str = ""
    DB_PASSWORD: SecretStr = SecretStr("")
    DB_DATABASE: str = "labledger"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @computed_field
    @property
    def database_url(self) -> str:
        """Build the SQLAlchemy connection URL from DATABASE_URL or DB_* settings."""
        if self.DATABASE_URL is not None:
            raw_url = self.DATABASE_URL.get_secret_value()
            if raw_url:
                return raw_url

        conn = "postgresql" if self.DB_CONNECTION == "postgres" else self.DB_CONNECTION

        if conn == "sqlite":
            return f"sqlite:///./{self.DB_DATABASE}.db"

        driver = self.DB_DRIVER or DEFAULT_DRIVERS[conn]
        port = self.DB_PORT or DEFAULT_PORTS[conn]
        password = self.DB_PASSWORD.get_secret_value() or None

        return URL.create(
            drivername=f"{conn}+{driver}",
            username=self.DB_USER or None,
            password=password,
            host=self.DB_HOST,
            port=port,
            database=self.DB_DATABASE,
        ).render_as_string(hide_password=False)

    def signing_secret(self) -> bytes:
        """Return secret bytes for HMAC digests (uses an ephemeral fallback if unset)."""
        configured = self.SECRET_KEY.get_secret_value()
        if configured:
            return configured.encode("utf-8")
        return _EPHEMERAL_FALLBACK_SECRET.encode("utf-8")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached `Settings` lazily (avoids import-time `.env` side effects)."""
    return Settings()
