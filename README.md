# LabLedger

**LabLedger** is a self-hosted **Infrastructure Inventory and Incident Management System** built with **FastAPI**, **Jinja2**, **HTMX**, **SQLAlchemy 2.0**, and **Alembic**.

Designed as a lightweight, offline-capable operations console combining IT asset management (CMDB) and an incident/maintenance service desk, LabLedger runs with zero external CDN dependencies and supports SQLite, PostgreSQL, and MySQL.

---

## Key Features & Modules

1. **Authentication & Sessions**
   - User registration (first registered user automatically becomes Administrator; subsequent accounts obey admin registration policy) and login by username or email.
   - Memory-hard password hashing (`hashlib.scrypt`, 128-bit random salt, constant-time verification) with passphrase-friendly validation (minimum 12 characters, common/contextual password checks).
   - Server-side database sessions storing only keyed HMAC-SHA256 digests, automatic session rotation on login, instant revocation on logout/deactivation/password reset, `HttpOnly; SameSite=Lax` cookies (`Secure` in production).
   - Layered CSRF protection: pure-ASGI Fetch Metadata (`Sec-Fetch-Site`) + `(scheme, netloc)` `Origin`/`Referer` verification + per-session synchronizer CSRF tokens.
   - Personal API Bearer tokens (`Authorization: Bearer ll_...`) stored hashed and managed in Settings.

2. **Users & Role-Based Access Control (RBAC)**
   - **Administrator (`admin`)**: Full system access, user & role lifecycle management (protected against self-deletion and removing/demoting the last active administrator), and global application settings.
   - **Operator (`operator`)**: Full CRUD over infrastructure assets, locations, hosted services, maintenance schedules, and incident triage/assignment/resolution.
   - **Viewer (`viewer`)**: Read-only access to operational views and audit logs, plus ability to report incidents, post incident comments, and manage personal preferences and API tokens.

3. **Infrastructure Assets**
   - Track physical servers, virtual machines, containers, routers, switches, and storage devices.
   - Stores hostname, validated IPv4/IPv6 address, operating system, asset tag, serial number, CPU/RAM/storage capacity, status (`active`, `maintenance`, `degraded`, `offline`, `decommissioned`), location, and notes.
   - Live HTMX search, multi-facet filtering (type, status, location), column sorting, and pagination.

4. **Locations**
   - Hierarchical facility modeling for **data centers**, **buildings**, **rooms**, and **racks** with cycle prevention, breadcrumb paths, capacity units, and assigned asset listings.

5. **Hosted Services**
   - Track hosted applications and platform services with environment (`production`, `staging`, `development`, `testing`, `lab`), validated `http`/`https` URL, status, owner, many-to-many host infrastructure assets, and service-to-service dependencies with cycle detection.

6. **Incidents**
   - Report and manage operational incidents (`INC-XXXX`) with severity (`critical`, `high`, `medium`, `low`), priority (`p1`–`p4`), status lifecycle (`open`, `investigating`, `identified`, `monitoring`, `resolved`, `closed`), operator assignment, resolution summary, affected assets/services, and timestamped comments & automated status timeline entries.

7. **Maintenance Windows**
   - Schedule maintenance windows (`MNT-XXXX`) linked to affected assets and/or services with strict time-range validation (`end_time > start_time`), status tracking (`scheduled`, `in_progress`, `completed`, `cancelled`), and automatic overlap conflict detection across shared assets and services.

8. **Activity Audit Logs**
   - Immutable operational audit trail recording actor, action, resource type/name, summary, structured change metadata, client IP, and timestamp across assets, locations, services, incidents, maintenance, users, authentication, and settings.

9. **Operational Dashboard**
   - Real-time metrics calculated directly from database state: total & active assets, asset breakdown by type and status, registered services, open incidents, incidents grouped by severity, upcoming maintenance windows, and recent activities.

10. **Settings & Preferences**
    - Persistent global application settings (site name, organization name, default timezone, page size, self-registration toggle, default registration role, session TTL, maintenance conflict enforcement).
    - Per-user preferences (dark/light console theme, IANA timezone, table page size, display name, password update) and personal API token management.

---

## Requirements

- Python **3.11+** (verified on Python 3.14)
- SQLite (bundled with Python), or PostgreSQL / MySQL with the corresponding driver uncommented in `requirements.txt`.

---

## Installation & Quick Start

```bash
# 1. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Create environment configuration
cp .env.example .env
# Edit .env and set a strong SECRET_KEY before production deployment:
# python -c "import secrets; print(secrets.token_urlsafe(48))"

# 4. Run database migrations
alembic upgrade head

# 5. (Optional) Seed sample development data
python -m app.database.seeders

# 6. Start the server
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` in your browser. Interactive OpenAPI documentation is available at `http://127.0.0.1:8000/docs` when `APP_ENV="development"`.

### Sample Seeded Accounts (Development Only)

If you ran `python -m app.database.seeders`, three demo accounts are created:

| Role | Username | Email | Password |
| --- | --- | --- | --- |
| Administrator | `admin` | `admin@labledger.local` | `LabLedger!Admin2026` |
| Operator | `operator` | `operator@labledger.local` | `LabLedger!Ops2026` |
| Viewer | `viewer` | `viewer@labledger.local` | `LabLedger!View2026` |

> **Production Note:** Do not run the sample seeder in production. Instead, start with a freshly migrated database and register the initial account at `/register` — the first user automatically becomes an Administrator, after which you can disable self-registration under **Settings → Global Application Settings**.

---

## Production Configuration

In `.env` for production deployments:

- Set `APP_ENV="production"` (disables `/docs`, `/redoc`, `/openapi.json`, enforces `Secure` session cookies, and enables `Strict-Transport-Security`).
- Set `DEBUG=false` (hides stack traces and returns RFC 9457 Problem Details with incident IDs on unhandled API errors).
- Set a strong random `SECRET_KEY` (at least 32 random bytes).
- Configure PostgreSQL or MySQL via `DB_CONNECTION` / `DB_*` or `DATABASE_URL` and deploy behind a TLS-terminating reverse proxy (e.g. Nginx or Caddy).

---

## REST API Overview

All JSON endpoints live under `/api` and return RFC 9457 `application/problem+json` error payloads. Authenticate using either a session cookie or `Authorization: Bearer <personal-api-token>`.

| Group | Endpoints |
| --- | --- |
| Auth | `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`, `GET/POST /api/auth/tokens`, `DELETE /api/auth/tokens/{id}` |
| Dashboard | `GET /api/dashboard` |
| Assets | `GET/POST /api/assets`, `GET/PATCH/DELETE /api/assets/{id}` |
| Locations | `GET/POST /api/locations`, `GET/PATCH/DELETE /api/locations/{id}` |
| Services | `GET/POST /api/services`, `GET/PATCH/DELETE /api/services/{id}` |
| Incidents | `GET/POST /api/incidents`, `GET/PATCH/DELETE /api/incidents/{id}`, `GET/POST /api/incidents/{id}/comments` |
| Maintenance | `GET/POST /api/maintenance`, `GET/PATCH/DELETE /api/maintenance/{id}` |
| Activity Logs | `GET /api/activity` |
| Users (Admin) | `GET/POST /api/users`, `GET/PATCH/DELETE /api/users/{id}` |
| Settings | `GET/PATCH /api/settings`, `GET/PATCH /api/settings/preferences` |
| Health | `GET /healthz` |

---

## Running Automated Tests

The test suite uses Python's standard library `unittest` and an isolated per-test temporary SQLite database (no extra test packages required):

```bash
python -m unittest discover -s tests -v
```

---

## Project Architecture

```text
app/
├── main.py                  # FastAPI app, lifespan, middleware, error handlers, router mounts
├── config.py                # Pydantic settings & Jinja2 filters
├── dependencies.py          # AuthN/AuthZ dependencies, CSRF verification, base template context
├── core/                    # Domain exceptions, scrypt/HMAC security, RBAC permissions, form parser
├── database/                # SQLAlchemy Base, lazy engine/session factory, standalone seeders
├── middleware/              # Pure-ASGI SecurityHeadersMiddleware & SameOriginCSRFMiddleware
├── models/                  # SQLAlchemy 2.0 ORM models (17 tables)
├── schemas/                 # Pydantic v2 request/response DTOs
├── services/                # Transport-agnostic domain services (shared by Web & API)
└── routes/
    ├── api/                 # Auto-discovered JSON REST API routers (/api/*)
    └── web/                 # Auto-discovered HTML/HTMX web routers
migrations/                  # Alembic migrations (batch-mode SQLite compatible)
static/                      # Self-hosted CSS, JS, and local htmx.min.js
templates/                   # Jinja2 base layout, full pages, and HTMX fragments
tests/                       # Automated unit and ASGI integration tests
```
