"""Tests for Locations, Infrastructure Assets, and Hosted Services (API & Web)."""

from __future__ import annotations

from tests.base import LabLedgerTestCase


class TestInventoryLocationsAndServices(LabLedgerTestCase):
    """Verify Milestone 2 CRUD, hierarchy cycles, filtering/sorting/pagination, and RBAC."""

    def test_location_hierarchy_cycle_prevention_and_asset_linking(self) -> None:
        self.register_and_login_api()

        dc = self.client.post(
            "/api/locations",
            json_body={"name": "DC-East", "location_type": "datacenter", "code": "DC1"},
        )
        self.assertEqual(dc.status_code, 201, dc.text)
        dc_id = dc.json()["id"]

        room = self.client.post(
            "/api/locations",
            json_body={"name": "Room 101", "location_type": "room", "parent_id": dc_id},
        )
        self.assertEqual(room.status_code, 201, room.text)
        room_id = room.json()["id"]

        rack = self.client.post(
            "/api/locations",
            json_body={
                "name": "Rack R01",
                "location_type": "rack",
                "parent_id": room_id,
                "capacity_units": 42,
            },
        )
        self.assertEqual(rack.status_code, 201, rack.text)
        rack_id = rack.json()["id"]
        self.assertEqual(rack.json()["path"], "DC-East / Room 101 / Rack R01")

        # Cycle attempt: making DC-East a child of Rack R01 must fail with 409
        cycle = self.client.patch(f"/api/locations/{dc_id}", json_body={"parent_id": rack_id})
        self.assertEqual(cycle.status_code, 409)

        # Link asset to rack and check count
        asset = self.client.post(
            "/api/assets",
            json_body={
                "name": "Core Hypervisor 01",
                "asset_type": "physical_server",
                "hostname": "pve-01.lab.local",
                "ip_address": "10.10.0.10",
                "operating_system": "Proxmox VE 8.2",
                "location_id": rack_id,
            },
        )
        self.assertEqual(asset.status_code, 201, asset.text)
        rack_detail = self.client.get(f"/api/locations/{rack_id}")
        self.assertEqual(rack_detail.json()["asset_count"], 1)

    def test_assets_search_filter_sort_pagination_and_ip_validation(self) -> None:
        self.register_and_login_api()

        # Invalid IP rejected with 422
        bad_ip = self.client.post(
            "/api/assets",
            json_body={
                "name": "Bad IP Host",
                "asset_type": "virtual_machine",
                "hostname": "bad.local",
                "ip_address": "999.999.999.999",
            },
        )
        self.assertEqual(bad_ip.status_code, 422)

        seed_assets = [
            ("Alpha Router", "router", "rtr-alpha.lab", "10.0.0.1", "active"),
            ("Beta Switch", "switch", "sw-beta.lab", "10.0.0.2", "active"),
            ("Gamma NAS", "storage_device", "nas-gamma.lab", "10.0.0.20", "degraded"),
            ("Delta Container", "container", "ctr-delta.lab", "10.0.1.5", "maintenance"),
        ]
        for name, atype, host, ip, st in seed_assets:
            resp = self.client.post(
                "/api/assets",
                json_body={
                    "name": name,
                    "asset_type": atype,
                    "hostname": host,
                    "ip_address": ip,
                    "status": st,
                },
            )
            self.assertEqual(resp.status_code, 201, resp.text)

        # Filter by status
        degraded = self.client.get("/api/assets", params={"status": "degraded"})
        self.assertEqual(degraded.status_code, 200)
        self.assertEqual(degraded.json()["total"], 1)
        self.assertEqual(degraded.json()["items"][0]["name"], "Gamma NAS")

        # Search + sort desc + pagination
        page1 = self.client.get(
            "/api/assets",
            params={"sort_by": "name", "sort_dir": "desc", "page": 1, "page_size": 2},
        )
        self.assertEqual(page1.status_code, 200)
        self.assertEqual(page1.json()["total"], 4)
        self.assertEqual(page1.json()["total_pages"], 2)
        self.assertEqual([a["name"] for a in page1.json()["items"]], ["Gamma NAS", "Delta Container"])

        # HTMX table fragment renders cleanly
        frag = self.client.get("/assets/table", params={"q": "Gamma"})
        self.assertEqual(frag.status_code, 200)
        self.assertIn("Gamma NAS", frag.text)
        self.assertNotIn("Alpha Router", frag.text)

    def test_services_multi_asset_and_dependency_cycle_protection(self) -> None:
        self.register_and_login_api()

        a1 = self.client.post(
            "/api/assets",
            json_body={"name": "DB Node 1", "asset_type": "virtual_machine", "hostname": "db-1.lab"},
        ).json()["id"]
        a2 = self.client.post(
            "/api/assets",
            json_body={"name": "App Node 1", "asset_type": "virtual_machine", "hostname": "app-1.lab"},
        ).json()["id"]

        # Unsafe javascript: URL must be rejected
        bad_url = self.client.post(
            "/api/services",
            json_body={"name": "BadSvc", "url": "javascript:alert(1)"},
        )
        self.assertEqual(bad_url.status_code, 422)

        db_svc = self.client.post(
            "/api/services",
            json_body={
                "name": "Primary Postgres",
                "environment": "production",
                "status": "operational",
                "asset_ids": [a1],
            },
        )
        self.assertEqual(db_svc.status_code, 201, db_svc.text)
        db_id = db_svc.json()["id"]

        app_svc = self.client.post(
            "/api/services",
            json_body={
                "name": "Portal Web",
                "environment": "production",
                "url": "https://portal.lab.local",
                "asset_ids": [a1, a2],
                "dependency_ids": [db_id],
            },
        )
        self.assertEqual(app_svc.status_code, 201, app_svc.text)
        app_id = app_svc.json()["id"]
        self.assertEqual(len(app_svc.json()["assets"]), 2)
        self.assertEqual(app_svc.json()["dependencies"][0]["id"], db_id)

        # Making Primary Postgres depend on Portal Web introduces a cycle -> 409
        cycle = self.client.patch(
            f"/api/services/{db_id}",
            json_body={"dependency_ids": [app_id]},
        )
        self.assertEqual(cycle.status_code, 409)

    def test_viewer_cannot_mutate_inventory_but_can_read(self) -> None:
        # First user is admin
        self.register_and_login_api(username="admin1", email="admin1@lab.local")
        # Second user self-registers as viewer
        self.client.clear_cookies()
        self.register_and_login_api(
            username="viewer1",
            email="viewer1@lab.local",
            password="viewer-strong-passphrase-123",
        )
        self.assertEqual(self.client.get("/api/assets").status_code, 200)
        self.assertEqual(self.client.get("/api/locations").status_code, 200)
        self.assertEqual(self.client.get("/api/services").status_code, 200)

        self.assertEqual(
            self.client.post(
                "/api/assets",
                json_body={"name": "Nope", "asset_type": "router", "hostname": "nope.lab"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/locations",
                json_body={"name": "Nope", "location_type": "rack"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/api/services", json_body={"name": "Nope"}).status_code,
            403,
        )
