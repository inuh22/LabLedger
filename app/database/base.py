"""SQLAlchemy declarative base and explicit model registration for Alembic."""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models (import models here for Alembic)."""


# Register all ORM models so Base.metadata always contains every table.
import app.models.activity_log  # noqa: E402, F401
import app.models.api_token  # noqa: E402, F401
import app.models.asset  # noqa: E402, F401
import app.models.incident  # noqa: E402, F401
import app.models.location  # noqa: E402, F401
import app.models.maintenance  # noqa: E402, F401
import app.models.service  # noqa: E402, F401
import app.models.session  # noqa: E402, F401
import app.models.setting  # noqa: E402, F401
import app.models.user  # noqa: E402, F401
