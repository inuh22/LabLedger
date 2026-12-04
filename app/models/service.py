"""Hosted application/service ORM model and association tables."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Integer, String, Table, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

service_assets = Table(
    "service_assets",
    Base.metadata,
    Column("service_id", Integer, ForeignKey("services.id", ondelete="CASCADE"), primary_key=True),
    Column("asset_id", Integer, ForeignKey("assets.id", ondelete="CASCADE"), primary_key=True),
)

service_dependencies = Table(
    "service_dependencies",
    Base.metadata,
    Column("service_id", Integer, ForeignKey("services.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "depends_on_id",
        Integer,
        ForeignKey("services.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    CheckConstraint("service_id <> depends_on_id", name="ck_service_dependencies_no_self"),
)


class Service(Base):
    """Hosted application or infrastructure service with asset hosts and service dependencies."""

    __tablename__ = "services"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    environment: Mapped[str] = mapped_column(
        String(32), nullable=False, default="production", index=True
    )
    url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="operational", index=True
    )
    owner_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    owner = relationship("User")
    assets = relationship("Asset", secondary=service_assets, back_populates="services")
    dependencies = relationship(
        "Service",
        secondary=service_dependencies,
        primaryjoin=id == service_dependencies.c.service_id,
        secondaryjoin=id == service_dependencies.c.depends_on_id,
        back_populates="dependents",
    )
    dependents = relationship(
        "Service",
        secondary=service_dependencies,
        primaryjoin=id == service_dependencies.c.depends_on_id,
        secondaryjoin=id == service_dependencies.c.service_id,
        back_populates="dependencies",
    )
    incidents = relationship("Incident", secondary="incident_services", back_populates="services")
    maintenance_windows = relationship(
        "MaintenanceWindow", secondary="maintenance_services", back_populates="services"
    )
