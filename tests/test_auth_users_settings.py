"""Tests for authentication, sessions, CSRF, RBAC, user management, and settings."""

from __future__ import annotations

from app.config import get_settings
from tests.base import LabLedgerTestCase


class TestAuthUsersAndSettings(LabLedgerTestCase):
    """Verify Milestone 1 core security, RBAC, users, tokens, and settings."""

    def test_first_user_becomes_admin_and_second_is_viewer(self) -> None:
        first = self.client.post(
            "/api/auth/register",
            json_body={
                "username": "alice",
                "email": "alice@lab.local",
                "full_name": "Alice Ops",
                "password": "my-very-strong-passphrase-one",
            },
        )
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(first.json()["role"], "admin")

        second = self.client.post(
            "/api/auth/register",
            json_body={
                "username": "bob",
                "email": "bob@lab.local",
                "full_name": "Bob Viewer",
                "password": "my-very-strong-passphrase-two",
            },
        )
        self.assertEqual(second.status_code, 201, second.text)
        self.assertEqual(second.json()["role"], "viewer")

        # Duplicate registration fails with 409 Conflict
        dup = self.client.post(
            "/api/auth/register",
            json_body={
                "username": "alice",
                "email": "other@lab.local",
                "full_name": "Alice Two",
                "password": "unique-valid-passphrase-nine",
            },
        )
        self.assertEqual(dup.status_code, 409)

    def test_password_policy_rejects_short_common_and_contextual_passwords(self) -> None:
        for bad_pw in ("shortpw", "password123456", "alice-super-secret-99"):
            resp = self.client.post(
                "/api/auth/register",
                json_body={
                    "username": "alice",
                    "email": "alice@lab.local",
                    "full_name": "Alice Ops",
                    "password": bad_pw,
                },
            )
            self.assertEqual(resp.status_code, 422, f"Expected 422 for {bad_pw}, got {resp.status_code}")

    def test_session_login_rotation_and_logout_revocation(self) -> None:
        self.register_and_login_api(username="alice", email="alice@lab.local")
        cookie_name = get_settings().SESSION_COOKIE_NAME
        first_cookie = self.client.cookies.get(cookie_name)
        self.assertTrue(first_cookie)

        # Authenticated /api/auth/me works
        me = self.client.get("/api/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["username"], "alice")

        # Re-login rotates the session token (anti-session-fixation)
        relogin = self.client.post(
            "/api/auth/login",
            json_body={"identifier": "alice@lab.local", "password": "correct-horse-battery-staple"},
        )
        self.assertEqual(relogin.status_code, 200)
        second_cookie = self.client.cookies.get(cookie_name)
        self.assertNotEqual(first_cookie, second_cookie)

        # Old cookie must be revoked
        self.client.cookies[cookie_name] = first_cookie
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

        # New cookie works until logout
        self.client.cookies[cookie_name] = second_cookie
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        logout = self.client.post("/api/auth/logout")
        self.assertEqual(logout.status_code, 200)
        self.client.cookies[cookie_name] = second_cookie
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_bearer_api_token_lifecycle(self) -> None:
        login_data = self.register_and_login_api(issue_api_token=True)
        raw_token = login_data["api_token"]
        token_id = login_data["api_token_id"]
        self.assertTrue(raw_token.startswith("ll_"))

        # Clear cookies and authenticate solely with Bearer token
        self.client.clear_cookies()
        me = self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {raw_token}"})
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["username"], "admin")

        # Revoke token and verify it is immediately rejected
        rev = self.client.delete(
            f"/api/auth/tokens/{token_id}",
            headers={"Authorization": f"Bearer {raw_token}"},
        )
        self.assertEqual(rev.status_code, 200)
        self.assertEqual(
            self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {raw_token}"}).status_code,
            401,
        )

    def test_csrf_protection_blocks_cross_site_and_missing_form_token(self) -> None:
        self.register_and_login_api()

        # Cross-site Sec-Fetch-Site is rejected by middleware
        blocked = self.client.post(
            "/settings/preferences",
            data={"full_name": "Evil Name"},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        self.assertEqual(blocked.status_code, 403)

        # Mismatched Origin is rejected by middleware
        bad_origin = self.client.post(
            "/settings/preferences",
            data={"full_name": "Evil Name"},
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(bad_origin.status_code, 403)

        # Missing synchronizer CSRF token on web form is rejected
        no_csrf = self.client.post(
            "/settings/preferences",
            data={"full_name": "No CSRF"},
        )
        self.assertEqual(no_csrf.status_code, 403)

        # Valid synchronizer CSRF token succeeds
        page = self.client.get("/settings")
        self.assertEqual(page.status_code, 200)
        csrf = self.extract_csrf(page.text)
        ok = self.client.post(
            "/settings/preferences",
            data={
                "csrf_token": csrf,
                "full_name": "Updated Admin",
                "pref_theme": "light",
                "pref_timezone": "UTC",
                "pref_page_size": "50",
            },
        )
        self.assertEqual(ok.status_code, 303)
        self.assertEqual(self.client.get("/api/auth/me").json()["pref_theme"], "light")

    def test_rbac_user_management_and_last_admin_protection(self) -> None:
        admin_data = self.register_and_login_api(username="rootadmin", email="root@lab.local")
        admin_id = admin_data["user"]["id"]

        # Create operator and viewer
        op_resp = self.client.post(
            "/api/users",
            json_body={
                "username": "ops1",
                "email": "ops1@lab.local",
                "full_name": "Ops One",
                "password": "operator-passphrase-1234",
                "role": "operator",
            },
        )
        self.assertEqual(op_resp.status_code, 201, op_resp.text)
        op_id = op_resp.json()["id"]

        # Cannot demote or deactivate or delete last admin
        self.assertEqual(
            self.client.patch(f"/api/users/{admin_id}", json_body={"role": "operator"}).status_code,
            409,
        )
        self.assertEqual(
            self.client.patch(f"/api/users/{admin_id}", json_body={"is_active": False}).status_code,
            409,
        )
        self.assertEqual(self.client.delete(f"/api/users/{admin_id}").status_code, 409)

        # Switch to operator and confirm users & app settings management are forbidden
        self.client.clear_cookies()
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json_body={"identifier": "ops1", "password": "operator-passphrase-1234"},
            ).status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/users").status_code, 403)
        self.assertEqual(
            self.client.patch("/api/settings", json_body={"settings": {"site_name": "Hacked"}}).status_code,
            403,
        )

        # Admin can update global settings and disable self-registration
        self.client.clear_cookies()
        self.client.post(
            "/api/auth/login",
            json_body={"identifier": "rootadmin", "password": "correct-horse-battery-staple"},
        )
        upd = self.client.patch(
            "/api/settings",
            json_body={"settings": {"organization_name": "Core Lab", "allow_self_registration": False}},
        )
        self.assertEqual(upd.status_code, 200, upd.text)
        self.assertEqual(
            self.client.post(
                "/api/auth/register",
                json_body={
                    "username": "outsider",
                    "email": "out@lab.local",
                    "full_name": "Outsider",
                    "password": "outsider-passphrase-1234",
                },
            ).status_code,
            403,
        )

        # Admin can delete operator cleanly
        self.assertEqual(self.client.delete(f"/api/users/{op_id}").status_code, 200)
