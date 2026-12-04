"""Idempotent standalone database seeder populating a realistic LabLedger environment."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.asset import Asset
from app.models.incident import Incident, IncidentComment
from app.models.location import Location
from app.models.maintenance import MaintenanceWindow
from app.models.service import Service
from app.models.user import User
from app.services.activity_service import record_activity
from app.services.setting_service import ensure_default_settings


def _get_or_create_user(
    db: Session,
    *,
    username: str,
    email: str,
    full_name: str,
    password: str,
    role: str,
) -> User:
    existing = db.scalar(select(User).where(User.username == username))
    if existing is not None:
        return existing
    user = User(
        username=username,
        email=email,
        full_name=full_name,
        password_hash=hash_password(password),
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


def _get_or_create_location(
    db: Session,
    *,
    code: str,
    name: str,
    location_type: str,
    parent: Location | None = None,
    address: str | None = None,
    capacity_units: int | None = None,
    description: str | None = None,
) -> Location:
    existing = db.scalar(select(Location).where(Location.code == code))
    if existing is not None:
        return existing
    loc = Location(
        code=code,
        name=name,
        location_type=location_type,
        parent_id=parent.id if parent else None,
        address=address,
        capacity_units=capacity_units,
        description=description,
    )
    db.add(loc)
    db.flush()
    return loc


def _get_or_create_asset(db: Session, *, asset_tag: str, **kwargs) -> Asset:
    existing = db.scalar(select(Asset).where(Asset.asset_tag == asset_tag))
    if existing is not None:
        return existing
    asset = Asset(asset_tag=asset_tag, **kwargs)
    db.add(asset)
    db.flush()
    return asset


def _get_or_create_service(
    db: Session,
    *,
    slug: str,
    assets: list[Asset],
    dependencies: list[Service],
    **kwargs,
) -> Service:
    existing = db.scalar(select(Service).where(Service.slug == slug))
    if existing is not None:
        return existing
    svc = Service(slug=slug, **kwargs)
    svc.assets = assets
    svc.dependencies = dependencies
    db.add(svc)
    db.flush()
    return svc


def seed(db: Session) -> None:
    """Populate initial users, locations, assets, services, incidents, and maintenance idempotently."""
    ensure_default_settings(db)

    admin = _get_or_create_user(
        db,
        username="admin",
        email="admin@labledger.local",
        full_name="Jordan Vance",
        password="LabLedger!Admin2026",
        role="admin",
    )
    operator = _get_or_create_user(
        db,
        username="operator",
        email="operator@labledger.local",
        full_name="Morgan Reyes",
        password="LabLedger!Ops2026",
        role="operator",
    )
    viewer = _get_or_create_user(
        db,
        username="viewer",
        email="viewer@labledger.local",
        full_name="Taylor Chen",
        password="LabLedger!View2026",
        role="viewer",
    )

    dc = _get_or_create_location(
        db,
        code="DC-EAST-1",
        name="Primary Data Center",
        location_type="datacenter",
        address="420 Infrastructure Way, Suite 100",
        description="Primary self-hosted colocation cage with redundant power.",
    )
    bldg = _get_or_create_location(
        db,
        code="BLDG-A",
        name="Operations Building A",
        location_type="building",
        parent=dc,
        description="Main compute and network operations wing.",
    )
    room = _get_or_create_location(
        db,
        code="RM-101",
        name="Server Room 101",
        location_type="room",
        parent=bldg,
        description="Cold-aisle contained server room.",
    )
    rack1 = _get_or_create_location(
        db,
        code="RACK-A01",
        name="Rack A01 — Compute",
        location_type="rack",
        parent=room,
        capacity_units=42,
        description="Hypervisors and application workloads.",
    )
    rack2 = _get_or_create_location(
        db,
        code="RACK-A02",
        name="Rack A02 — Network & Storage",
        location_type="rack",
        parent=room,
        capacity_units=42,
        description="Core routing, top-of-rack switching, and ZFS storage.",
    )

    pve1 = _get_or_create_asset(
        db,
        asset_tag="SRV-001",
        name="PVE Hypervisor 01",
        asset_type="physical_server",
        hostname="pve-01.lab.internal",
        ip_address="10.20.0.11",
        operating_system="Proxmox VE 8.2",
        status="active",
        location_id=rack1.id,
        cpu_cores=32,
        memory_gb=256,
        storage_gb=4000,
        serial_number="SN-PVE-9001",
        description="Primary virtualization cluster node 1.",
    )
    pve2 = _get_or_create_asset(
        db,
        asset_tag="SRV-002",
        name="PVE Hypervisor 02",
        asset_type="physical_server",
        hostname="pve-02.lab.internal",
        ip_address="10.20.0.12",
        operating_system="Proxmox VE 8.2",
        status="active",
        location_id=rack1.id,
        cpu_cores=32,
        memory_gb=256,
        storage_gb=4000,
        serial_number="SN-PVE-9002",
        description="Primary virtualization cluster node 2.",
    )
    k8s_vm = _get_or_create_asset(
        db,
        asset_tag="VM-010",
        name="K8S Worker 01",
        asset_type="virtual_machine",
        hostname="k8s-w01.lab.internal",
        ip_address="10.20.10.21",
        operating_system="Ubuntu Server 24.04 LTS",
        status="active",
        location_id=rack1.id,
        cpu_cores=8,
        memory_gb=32,
        storage_gb=250,
        description="General application Kubernetes worker VM.",
    )
    auth_ctr = _get_or_create_asset(
        db,
        asset_tag="CTR-004",
        name="Auth Proxy Container",
        asset_type="container",
        hostname="auth-gw-01.lab.internal",
        ip_address="10.20.20.14",
        operating_system="Alpine Linux 3.20",
        status="degraded",
        location_id=rack1.id,
        cpu_cores=2,
        memory_gb=4,
        storage_gb=20,
        description="OIDC and reverse-proxy authentication gateway container.",
    )
    router = _get_or_create_asset(
        db,
        asset_tag="NET-R01",
        name="Core Edge Router",
        asset_type="router",
        hostname="rtr-core-01.lab.internal",
        ip_address="10.20.0.1",
        operating_system="OPNsense 24.7",
        status="active",
        location_id=rack2.id,
        cpu_cores=8,
        memory_gb=16,
        storage_gb=128,
        description="Dual-WAN BGP/WireGuard edge router and firewall.",
    )
    switch = _get_or_create_asset(
        db,
        asset_tag="NET-SW01",
        name="ToR 10GbE Switch A",
        asset_type="switch",
        hostname="sw-tor-a.lab.internal",
        ip_address="10.20.0.2",
        operating_system="SONiC 202405",
        status="maintenance",
        location_id=rack2.id,
        description="24-port SFP+ top-of-rack core aggregation switch.",
    )
    nas = _get_or_create_asset(
        db,
        asset_tag="STR-001",
        name="TrueNAS Primary Array",
        asset_type="storage_device",
        hostname="nas-01.lab.internal",
        ip_address="10.20.0.30",
        operating_system="TrueNAS SCALE 24.04",
        status="active",
        location_id=rack2.id,
        cpu_cores=16,
        memory_gb=128,
        storage_gb=64000,
        description="NVMe + RAIDZ2 shared NFS/iSCSI storage array.",
    )

    pg_svc = _get_or_create_service(
        db,
        slug="primary-postgresql-cluster",
        name="Primary PostgreSQL Cluster",
        description="HA PostgreSQL 16 backing internal platform applications.",
        environment="production",
        url="https://db-admin.lab.internal",
        status="operational",
        owner_id=operator.id,
        assets=[pve1, nas],
        dependencies=[],
    )
    sso_svc = _get_or_create_service(
        db,
        slug="identity-sso-gateway",
        name="Identity & SSO Gateway",
        description="Centralized OIDC/LDAP authentication provider for internal tools.",
        environment="production",
        url="https://auth.lab.internal",
        status="degraded",
        owner_id=admin.id,
        assets=[auth_ctr, pve1],
        dependencies=[pg_svc],
    )
    git_svc = _get_or_create_service(
        db,
        slug="internal-git-forge",
        name="Internal Git Forge",
        description="Self-hosted Git repositories and CI runner coordinator.",
        environment="production",
        url="https://git.lab.internal",
        status="operational",
        owner_id=operator.id,
        assets=[k8s_vm, nas],
        dependencies=[pg_svc, sso_svc],
    )
    _get_or_create_service(
        db,
        slug="prometheus-grafana-stack",
        name="Prometheus & Grafana Stack",
        description="Metrics scraping, alerting, and infrastructure dashboards.",
        environment="lab",
        url="https://metrics.lab.internal",
        status="operational",
        owner_id=operator.id,
        assets=[pve2, router],
        dependencies=[],
    )

    now = datetime.now(UTC)

    if db.scalar(select(Incident).where(Incident.reference == "INC-0001")) is None:
        inc1 = Incident(
            reference="INC-0001",
            title="Elevated token verification latency on Identity & SSO Gateway",
            description="Users report 2-4s sign-in delays across internal apps. Container memory utilization is hovering near 92%.",
            severity="high",
            priority="p2",
            status="investigating",
            reporter_id=viewer.id,
            assignee_id=operator.id,
            started_at=now - timedelta(hours=3),
        )
        inc1.assets = [auth_ctr, pve1]
        inc1.services = [sso_svc, git_svc]
        db.add(inc1)
        db.flush()
        db.add(
            IncidentComment(
                incident_id=inc1.id,
                author_id=operator.id,
                comment_type="comment",
                body="Confirmed GC pauses on auth-gw-01. Preparing memory limit increase from 4GB to 8GB.",
            )
        )

    if db.scalar(select(Incident).where(Incident.reference == "INC-0002")) is None:
        inc2 = Incident(
            reference="INC-0002",
            title="SFP+ optical power warning on ToR Switch A port 12",
            description="SNMP telemetry flagged low RX optical power (-14.2 dBm) on uplink port 12.",
            severity="critical",
            priority="p1",
            status="open",
            reporter_id=operator.id,
            assignee_id=admin.id,
            started_at=now - timedelta(hours=1),
        )
        inc2.assets = [switch]
        inc2.services = []
        db.add(inc2)
        db.flush()

    if db.scalar(select(Incident).where(Incident.reference == "INC-0003")) is None:
        inc3 = Incident(
            reference="INC-0003",
            title="Nightly ZFS snapshot replication delayed",
            description="Offsite backup replication exceeded its 2-hour window due to large container image layers.",
            severity="low",
            priority="p4",
            status="resolved",
            reporter_id=operator.id,
            assignee_id=operator.id,
            resolution_summary="Pruned stale build cache datasets and adjusted replication bandwidth schedule.",
            started_at=now - timedelta(days=2),
            resolved_at=now - timedelta(days=1, hours=20),
        )
        inc3.assets = [nas]
        inc3.services = [pg_svc]
        db.add(inc3)
        db.flush()

    if db.scalar(select(MaintenanceWindow).where(MaintenanceWindow.reference == "MNT-0001")) is None:
        mnt1 = MaintenanceWindow(
            reference="MNT-0001",
            title="ToR Switch A firmware upgrade & optic replacement",
            description="Upgrade SONiC image and replace degraded SFP+ optic on port 12 during low-traffic window.",
            status="scheduled",
            start_time=now + timedelta(days=1, hours=2),
            end_time=now + timedelta(days=1, hours=4),
            created_by_id=admin.id,
            assigned_to_id=operator.id,
        )
        mnt1.assets = [switch, router]
        mnt1.services = [sso_svc]
        db.add(mnt1)

    if db.scalar(select(MaintenanceWindow).where(MaintenanceWindow.reference == "MNT-0002")) is None:
        mnt2 = MaintenanceWindow(
            reference="MNT-0002",
            title="PVE Hypervisor 02 kernel security patching",
            description="Live-migrate workloads off pve-02, apply Linux 6.8 security updates, and reboot.",
            status="scheduled",
            start_time=now + timedelta(days=3, hours=1),
            end_time=now + timedelta(days=3, hours=3),
            created_by_id=operator.id,
            assigned_to_id=operator.id,
        )
        mnt2.assets = [pve2]
        mnt2.services = []
        db.add(mnt2)

    record_activity(
        db,
        actor=admin,
        action="system.seeded",
        resource_type="settings",
        resource_name="LabLedger",
        summary="Initialized sample LabLedger infrastructure inventory and incident dataset",
    )
    db.commit()
