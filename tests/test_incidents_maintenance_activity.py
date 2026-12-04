"""Tests for Incidents, Maintenance conflict validation, and Activity Logs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tests.base import LabLedgerTestCase


class TestIncidentsMaintenanceAndActivity(LabLedgerTestCase):
    """Verify Milestone 3 incident lifecycle, maintenance scheduling rules, and audit trail."""

    def test_incident_lifecycle_comments_assignment_and_rbac(self) -> None:
        self.register_and_login_api(username="admin", email="admin@lab.local")
        op_resp = self.client.post(
            "/api/users",
            json_body={
                "username": "oncall",
                "email": "oncall@lab.local",
                "full_name": "On-Call Operator",
                "password": "cobalt-nebula-falcon-7741",
                "role": "operator",
            },
        )
        self.assertEqual(op_resp.status_code, 201, op_resp.text)
        op = op_resp.json()
        viewer_resp = self.client.post(
            "/api/users",
            json_body={
                "username": "observer",
                "email": "observer@lab.local",
                "full_name": "Read Observer",
                "password": "amber-horizon-meadow-9182",
                "role": "viewer",
            },
        )
        self.assertEqual(viewer_resp.status_code, 201, viewer_resp.text)
        viewer = viewer_resp.json()

        asset = self.client.post(
            "/api/assets",
            json_body={"name": "Core Switch", "asset_type": "switch", "hostname": "sw-core.lab"},
        ).json()
        svc = self.client.post(
            "/api/services",
            json_body={"name": "Auth Gateway", "environment": "production", "asset_ids": [asset["id"]]},
        ).json()

        # Viewer can report an incident and post a comment, but cannot triage/resolve
        self.client.clear_cookies()
        v_login = self.client.post(
            "/api/auth/login",
            json_body={"identifier": "observer", "password": "amber-horizon-meadow-9182"},
        )
        self.assertEqual(v_login.status_code, 200, v_login.text)
        inc_resp = self.client.post(
            "/api/incidents",
            json_body={
                "title": "Elevated latency on Auth Gateway",
                "description": "P99 jumped above 1200ms across cluster.",
                "severity": "high",
                "priority": "p2",
                "asset_ids": [asset["id"]],
                "service_ids": [svc["id"]],
            },
        )
        self.assertEqual(inc_resp.status_code, 201, inc_resp.text)
        inc = inc_resp.json()
        self.assertTrue(inc["reference"].startswith("INC-"))
        self.assertEqual(len(inc["assets"]), 1)
        self.assertEqual(len(inc["services"]), 1)

        c_resp = self.client.post(
            f"/api/incidents/{inc['id']}/comments",
            json_body={"body": "Observed packet drops on port Gi1/0/24."},
        )
        self.assertEqual(c_resp.status_code, 201)

        # Viewer cannot update status or assign
        self.assertEqual(
            self.client.patch(f"/api/incidents/{inc['id']}", json_body={"status": "resolved"}).status_code,
            403,
        )

        # Operator logs in, cannot assign to a viewer (422), assigns to self, resolves incident
        self.client.clear_cookies()
        o_login = self.client.post(
            "/api/auth/login",
            json_body={"identifier": "oncall", "password": "cobalt-nebula-falcon-7741"},
        )
        self.assertEqual(o_login.status_code, 200, o_login.text)
        bad_assign = self.client.patch(
            f"/api/incidents/{inc['id']}", json_body={"assignee_id": viewer["id"]}
        )
        self.assertEqual(bad_assign.status_code, 422)

        resolved = self.client.patch(
            f"/api/incidents/{inc['id']}",
            json_body={
                "assignee_id": op["id"],
                "status": "resolved",
                "resolution_summary": "Replaced faulty SFP+ transceiver on uplink.",
            },
        )
        self.assertEqual(resolved.status_code, 200, resolved.text)
        body = resolved.json()
        self.assertEqual(body["status"], "resolved")
        self.assertIsNotNone(body["resolved_at"])
        self.assertEqual(body["assignee"]["id"], op["id"])
        # 1 manual comment + automated assignment + automated resolution timeline entries
        self.assertGreaterEqual(len(body["comments"]), 3)

    def test_maintenance_validation_and_conflict_detection(self) -> None:
        self.register_and_login_api()
        a1 = self.client.post(
            "/api/assets",
            json_body={"name": "PVE-01", "asset_type": "physical_server", "hostname": "pve-01.lab"},
        ).json()["id"]
        a2 = self.client.post(
            "/api/assets",
            json_body={"name": "PVE-02", "asset_type": "physical_server", "hostname": "pve-02.lab"},
        ).json()["id"]
        s1 = self.client.post(
            "/api/services",
            json_body={"name": "Metrics DB", "environment": "production", "asset_ids": [a1]},
        ).json()["id"]

        base = datetime.now(UTC) + timedelta(hours=2)

        # Invalid time range (end <= start) -> 422
        bad_range = self.client.post(
            "/api/maintenance",
            json_body={
                "title": "Inverted Window",
                "start_time": (base + timedelta(hours=2)).isoformat(),
                "end_time": base.isoformat(),
                "asset_ids": [a1],
            },
        )
        self.assertEqual(bad_range.status_code, 422)

        # Missing affected assets and services -> 422
        no_targets = self.client.post(
            "/api/maintenance",
            json_body={
                "title": "No Targets",
                "start_time": base.isoformat(),
                "end_time": (base + timedelta(hours=1)).isoformat(),
            },
        )
        self.assertEqual(no_targets.status_code, 422)

        # Valid window 1 on a1 + s1: [base, base + 2h)
        w1 = self.client.post(
            "/api/maintenance",
            json_body={
                "title": "PVE-01 Firmware Update",
                "start_time": base.isoformat(),
                "end_time": (base + timedelta(hours=2)).isoformat(),
                "asset_ids": [a1],
                "service_ids": [s1],
            },
        )
        self.assertEqual(w1.status_code, 201, w1.text)
        w1_id = w1.json()["id"]

        # Overlapping window on same asset -> 409 Conflict
        overlap_asset = self.client.post(
            "/api/maintenance",
            json_body={
                "title": "Conflicting Kernel Patch",
                "start_time": (base + timedelta(minutes=30)).isoformat(),
                "end_time": (base + timedelta(hours=3)).isoformat(),
                "asset_ids": [a1],
            },
        )
        self.assertEqual(overlap_asset.status_code, 409)
        self.assertIn("MNT-", overlap_asset.json()["detail"])

        # Overlapping window on same service (different asset) -> 409 Conflict
        overlap_svc = self.client.post(
            "/api/maintenance",
            json_body={
                "title": "Conflicting Metrics Upgrade",
                "start_time": (base + timedelta(hours=1)).isoformat(),
                "end_time": (base + timedelta(hours=2, minutes=30)).isoformat(),
                "asset_ids": [a2],
                "service_ids": [s1],
            },
        )
        self.assertEqual(overlap_svc.status_code, 409)

        # Overlapping window on completely disjoint asset -> 201 OK
        disjoint = self.client.post(
            "/api/maintenance",
            json_body={
                "title": "PVE-02 Independent Patch",
                "start_time": (base + timedelta(minutes=30)).isoformat(),
                "end_time": (base + timedelta(hours=1, minutes=30)).isoformat(),
                "asset_ids": [a2],
            },
        )
        self.assertEqual(disjoint.status_code, 201, disjoint.text)

        # Back-to-back non-overlapping window on a1: [base + 2h, base + 3h) -> 201 OK
        adjacent = self.client.post(
            "/api/maintenance",
            json_body={
                "title": "PVE-01 Post-Patch Validation",
                "start_time": (base + timedelta(hours=2)).isoformat(),
                "end_time": (base + timedelta(hours=3)).isoformat(),
                "asset_ids": [a1],
            },
        )
        self.assertEqual(adjacent.status_code, 201, adjacent.text)

        # Cancelling w1 frees up its slot for a new window
        cancel = self.client.patch(f"/api/maintenance/{w1_id}", json_body={"status": "cancelled"})
        self.assertEqual(cancel.status_code, 200)
        rescheduled = self.client.post(
            "/api/maintenance",
            json_body={
                "title": "Replacement Firmware Window",
                "start_time": base.isoformat(),
                "end_time": (base + timedelta(hours=1)).isoformat(),
                "asset_ids": [a1],
            },
        )
        self.assertEqual(rescheduled.status_code, 201, rescheduled.text)

    def test_activity_logs_record_and_filter_across_modules(self) -> None:
        self.register_and_login_api()
        a = self.client.post(
            "/api/assets",
            json_body={"name": "Edge Router", "asset_type": "router", "hostname": "rtr-edge.lab"},
        ).json()
        self.client.post(
            "/api/incidents",
            json_body={
                "title": "BGP flap",
                "description": "Peer reset.",
                "severity": "critical",
                "priority": "p1",
                "asset_ids": [a["id"]],
            },
        )
        base = datetime.now(UTC) + timedelta(hours=4)
        self.client.post(
            "/api/maintenance",
            json_body={
                "title": "IOS Upgrade",
                "start_time": base.isoformat(),
                "end_time": (base + timedelta(hours=1)).isoformat(),
                "asset_ids": [a["id"]],
            },
        )

        all_logs = self.client.get("/api/activity", params={"page_size": 50})
        self.assertEqual(all_logs.status_code, 200)
        actions = {row["action"] for row in all_logs.json()["items"]}
        self.assertTrue({"asset.created", "incident.created", "maintenance.scheduled"}.issubset(actions))

        inc_only = self.client.get("/api/activity", params={"resource_type": "incident"})
        self.assertEqual(inc_only.status_code, 200)
        self.assertGreaterEqual(inc_only.json()["total"], 1)
        self.assertTrue(all(r["resource_type"] == "incident" for r in inc_only.json()["items"]))

        # Web page renders cleanly
        page = self.client.get("/activity")
        self.assertEqual(page.status_code, 200)
        self.assertIn("maintenance.scheduled", page.text)
