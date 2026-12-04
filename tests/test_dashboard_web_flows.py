"""End-to-end tests for Dashboard metrics, Seeder idempotency, and Web UI workflows."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.database.seeders.lab_seeder import seed
from tests.base import LabLedgerTestCase


class TestDashboardSeedersAndWebFlows(LabLedgerTestCase):
    """Verify real dashboard statistics, idempotent seeding, and full HTML/HTMX user flows."""

    def test_seeder_idempotency_and_dashboard_live_metrics(self) -> None:
        with self.SessionLocal() as db:
            seed(db)
            seed(db)  # Must be 100% idempotent

        # Sign in as seeded admin
        login = self.client.post(
            "/api/auth/login",
            json_body={"identifier": "admin", "password": "LabLedger!Admin2026"},
        )
        self.assertEqual(login.status_code, 200, login.text)

        dash_resp = self.client.get("/api/dashboard")
        self.assertEqual(dash_resp.status_code, 200, dash_resp.text)
        dash = dash_resp.json()

        # Verify every dashboard statistic matches actual seeded data
        self.assertEqual(dash["total_assets"], 7)
        self.assertEqual(dash["active_assets"], 5)
        self.assertEqual(dash["assets_by_type"]["physical_server"], 2)
        self.assertEqual(dash["assets_by_type"]["virtual_machine"], 1)
        self.assertEqual(dash["assets_by_type"]["container"], 1)
        self.assertEqual(dash["assets_by_type"]["router"], 1)
        self.assertEqual(dash["assets_by_type"]["switch"], 1)
        self.assertEqual(dash["assets_by_type"]["storage_device"], 1)
        self.assertEqual(dash["assets_by_status"]["active"], 5)
        self.assertEqual(dash["assets_by_status"]["degraded"], 1)
        self.assertEqual(dash["assets_by_status"]["maintenance"], 1)
        self.assertEqual(dash["total_locations"], 5)
        self.assertEqual(dash["total_services"], 4)
        self.assertEqual(dash["total_incidents"], 3)
        self.assertEqual(dash["open_incidents"], 2)
        self.assertEqual(dash["incidents_by_severity"]["critical"], 1)
        self.assertEqual(dash["incidents_by_severity"]["high"], 1)
        self.assertEqual(dash["incidents_by_severity"]["low"], 1)
        self.assertEqual(dash["open_incidents_by_severity"]["critical"], 1)
        self.assertEqual(dash["open_incidents_by_severity"]["high"], 1)
        self.assertEqual(dash["open_incidents_by_severity"]["low"], 0)
        self.assertEqual(dash["upcoming_maintenance_count"], 2)
        self.assertEqual(len(dash["upcoming_maintenance"]), 2)
        self.assertGreaterEqual(len(dash["recent_activities"]), 1)

        # Verify web dashboard renders real metrics & security headers
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn("Operational Dashboard", home.text)
        self.assertIn("INC-0001", home.text)
        self.assertIn("MNT-0001", home.text)
        self.assertEqual(home.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(home.headers.get("x-frame-options"), "SAMEORIGIN")
        self.assertIn("default-src 'self'", home.headers.get("content-security-policy", ""))

    def test_unauthenticated_web_redirects_to_login_and_full_web_crud_flow(self) -> None:
        # Unauthenticated visit to / redirects to /login
        redir = self.client.get("/")
        self.assertEqual(redir.status_code, 303)
        self.assertTrue(redir.headers["location"].startswith("/login"))

        # Register via HTML form (first user -> admin)
        reg = self.client.post(
            "/register",
            data={
                "full_name": "Elena Rostova",
                "username": "elena",
                "email": "elena@lab.local",
                "password": "aurora-crimson-bridge-9981",
            },
            follow_redirects=True,
        )
        self.assertEqual(reg.status_code, 200)
        self.assertIn("Operational Dashboard", reg.text)
        csrf = self.extract_csrf(reg.text)

        # Create Location via web form
        loc_post = self.client.post(
            "/locations",
            data={
                "csrf_token": csrf,
                "name": "Lab Rack 09",
                "location_type": "rack",
                "code": "R09",
                "capacity_units": "42",
            },
            follow_redirects=True,
        )
        self.assertEqual(loc_post.status_code, 200)
        self.assertIn("Lab Rack 09", loc_post.text)

        # Create Asset via web form
        asset_post = self.client.post(
            "/assets",
            data={
                "csrf_token": csrf,
                "name": "Compute Node 09",
                "asset_type": "physical_server",
                "hostname": "node09.lab.local",
                "ip_address": "10.30.0.9",
                "operating_system": "Debian 12",
                "status": "active",
                "location_id": "1",
            },
            follow_redirects=True,
        )
        self.assertEqual(asset_post.status_code, 200)
        self.assertIn("Compute Node 09", asset_post.text)
        self.assertIn("node09.lab.local", asset_post.text)

        # Create Service via web form
        svc_post = self.client.post(
            "/services",
            data=[
                ("csrf_token", csrf),
                ("name", "Backup Vault"),
                ("environment", "production"),
                ("status", "operational"),
                ("url", "https://backup.lab.local"),
                ("asset_ids", "1"),
            ],
            follow_redirects=True,
        )
        self.assertEqual(svc_post.status_code, 200)
        self.assertIn("Backup Vault", svc_post.text)

        # Report Incident + post comment via web form
        inc_post = self.client.post(
            "/incidents",
            data=[
                ("csrf_token", csrf),
                ("title", "SMART warning on drive bay 2"),
                ("description", "Reallocated sector count increased."),
                ("severity", "high"),
                ("priority", "p2"),
                ("asset_ids", "1"),
                ("service_ids", "1"),
            ],
            follow_redirects=True,
        )
        self.assertEqual(inc_post.status_code, 200)
        self.assertIn("INC-0001", inc_post.text)

        comment_post = self.client.post(
            "/incidents/1/comments",
            data={"csrf_token": csrf, "body": "Spare drive staged for swap."},
            follow_redirects=True,
        )
        self.assertEqual(comment_post.status_code, 200)
        self.assertIn("Spare drive staged for swap.", comment_post.text)

        # Schedule Maintenance via web form
        start_dt = (datetime.now(UTC) + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M")
        end_dt = (datetime.now(UTC) + timedelta(hours=7)).strftime("%Y-%m-%dT%H:%M")
        mnt_post = self.client.post(
            "/maintenance",
            data=[
                ("csrf_token", csrf),
                ("title", "Drive Bay 2 Hot Swap"),
                ("start_time", start_dt),
                ("end_time", end_dt),
                ("status", "scheduled"),
                ("asset_ids", "1"),
            ],
            follow_redirects=True,
        )
        self.assertEqual(mnt_post.status_code, 200)
        self.assertIn("MNT-0001", mnt_post.text)

        # Verify all primary pages return 200 cleanly
        for path in ("/", "/assets", "/locations", "/services", "/incidents", "/maintenance", "/activity", "/users", "/settings", "/healthz"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, f"GET {path} failed with {resp.status_code}")

        # Logout via web form clears session
        logout = self.client.post("/logout", data={"csrf_token": csrf})
        self.assertEqual(logout.status_code, 303)
        self.assertEqual(self.client.get("/").status_code, 303)
