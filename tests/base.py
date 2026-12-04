"""Shared isolated SQLite test base class for LabLedger unittest suites."""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.services.setting_service import ensure_default_settings
from tests.client import ASGITestClient

CSRF_META_RE = re.compile(r'<meta name="csrf-token" content="([^"]+)">')


class LabLedgerTestCase(unittest.TestCase):
    """Base test case provisioning a fresh temporary SQLite database per test."""

    def setUp(self) -> None:
        super().setUp()
        self._tmpdir = tempfile.TemporaryDirectory(prefix="labledger_test_")
        self.db_path = Path(self._tmpdir.name) / "test.db"
        self.engine = create_engine(
            f"sqlite:///{self.db_path}",
            connect_args={"check_same_thread": False},
        )

        @event.listens_for(self.engine, "connect")
        def _pragma(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(
            bind=self.engine, autocommit=False, autoflush=False, class_=Session
        )

        with self.SessionLocal() as db:
            ensure_default_settings(db)

        def _override_get_db():
            db = self.SessionLocal()
            try:
                yield db
            except Exception:
                db.rollback()
                raise
            finally:
                db.close()

        app.dependency_overrides[get_db] = _override_get_db
        self.client = ASGITestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.engine.dispose()
        self._tmpdir.cleanup()
        super().tearDown()

    def register_and_login_api(
        self,
        *,
        username: str = "admin",
        email: str = "admin@lab.local",
        full_name: str = "System Admin",
        password: str = "correct-horse-battery-staple",
        issue_api_token: bool = False,
    ) -> dict:
        """Helper to register a user and sign them in via the JSON API."""
        reg = self.client.post(
            "/api/auth/register",
            json_body={
                "username": username,
                "email": email,
                "full_name": full_name,
                "password": password,
            },
        )
        self.assertEqual(reg.status_code, 201, reg.text)
        login = self.client.post(
            "/api/auth/login",
            json_body={
                "identifier": username,
                "password": password,
                "issue_api_token": issue_api_token,
            },
        )
        self.assertEqual(login.status_code, 200, login.text)
        return login.json()

    def extract_csrf(self, html: str) -> str:
        """Extract the synchronizer CSRF token from a rendered HTML page."""
        match = CSRF_META_RE.search(html)
        self.assertIsNotNone(match, "CSRF meta tag not found in HTML response")
        return match.group(1) if match else ""
