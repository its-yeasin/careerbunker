import unittest

from tests.base import STRONG_PASSWORD, new_client, register_user

from app.db import core as db_core, migrations, session_scope
from app.workers import queue


class AdminTests(unittest.TestCase):
    def _make_admin_and_user(self):
        admin_c = new_client()
        admin = register_user(admin_c)["user"]
        with session_scope() as db:
            db.update("users", admin["id"], {"role": "admin"})
        # Re-login so token reflects admin role cleanly (even though deps checks DB)
        user_c = new_client()
        user = register_user(user_c)["user"]
        return admin_c, admin, user_c, user

    def test_first_user_is_admin_on_fresh_database(self):
        prev_db = db_core._holder.database
        try:
            fresh = db_core.configure_database("sqlite:///:memory:")
            migrations.migrate(fresh)
            c1 = new_client()
            u1 = register_user(c1, "first-admin@example.com")["user"]
            c2 = new_client()
            u2 = register_user(c2, "second-user@example.com")["user"]
            self.assertEqual(u1["role"], "admin")
            self.assertEqual(u2["role"], "user")
        finally:
            db_core._holder.database = prev_db

    def test_non_admin_gets_403_on_admin_endpoints(self):
        _admin_c, _admin, user_c, user = self._make_admin_and_user()
        for path in ("/api/admin/overview", "/api/admin/users", "/api/admin/tasks", "/api/admin/runs", "/api/admin/activity", "/api/admin/sources", "/api/admin/settings"):
            self.assertEqual(user_c.get(path).status_code, 403, f"expected 403 for {path}")
        self.assertEqual(user_c.patch(f"/api/admin/users/{user['id']}", json={"role": "admin"}).status_code, 403)
        self.assertEqual(user_c.put("/api/admin/settings", json={"registration_open": False}).status_code, 403)
        self.assertEqual(user_c.post("/api/admin/maintenance", json={"action": "purge_tasks"}).status_code, 403)

    def test_admin_overview_users_tasks_sources_maintenance(self):
        admin_c, admin, user_c, user = self._make_admin_and_user()

        ov = admin_c.get("/api/admin/overview")
        self.assertEqual(ov.status_code, 200, ov.text)
        data = ov.json()
        for key in ("users", "jobs", "applications", "tasks", "runs_24h", "worker", "signups_trend", "system"):
            self.assertIn(key, data)
        self.assertEqual(len(data["signups_trend"]), 14)

        users = admin_c.get(f"/api/admin/users?q={user['email']}").json()
        self.assertEqual(users["total"], 1)
        self.assertIn("jobs_count", users["items"][0])
        self.assertIn("applications_count", users["items"][0])

        detail = admin_c.get(f"/api/admin/users/{user['id']}")
        self.assertEqual(detail.status_code, 200)
        self.assertIn("stats", detail.json())

        # Promote plan & verify email
        upd = admin_c.patch(f"/api/admin/users/{user['id']}", json={"plan": "pro", "email_verified": True})
        self.assertEqual(upd.status_code, 200, upd.text)
        self.assertEqual(upd.json()["plan"], "pro")
        self.assertTrue(upd.json()["email_verified"])

        # Cannot delete self
        self.assertEqual(admin_c.delete(f"/api/admin/users/{admin['id']}").status_code, 400)

        # Revoke sessions invalidates user token
        self.assertEqual(admin_c.post(f"/api/admin/users/{user['id']}/revoke-sessions").status_code, 200)
        self.assertEqual(user_c.get("/api/auth/me").status_code, 401)

        # Tasks list, retry, delete
        with session_scope() as db:
            t = queue.enqueue(db, "reminders.interviews", {})
            db.update("tasks", t["id"], {"status": "dead", "attempts": 3, "last_error": "boom"})
        tasks = admin_c.get("/api/admin/tasks?status=dead").json()
        self.assertTrue(any(x["id"] == t["id"] for x in tasks["items"]))
        retried = admin_c.post(f"/api/admin/tasks/{t['id']}/retry")
        self.assertEqual(retried.status_code, 200)
        self.assertEqual(retried.json()["status"], "queued")
        self.assertEqual(admin_c.delete(f"/api/admin/tasks/{t['id']}").status_code, 200)

        # Sources, runs, activity
        self.assertEqual(admin_c.get("/api/admin/sources").status_code, 200)
        self.assertEqual(admin_c.get("/api/admin/runs").status_code, 200)
        self.assertEqual(admin_c.get("/api/admin/activity").status_code, 200)

        # Maintenance actions
        for action in ("purge_tasks", "cleanup", "reindex_fingerprints"):
            m = admin_c.post("/api/admin/maintenance", json={"action": action})
            self.assertEqual(m.status_code, 200, m.text)
            self.assertTrue(m.json()["ok"])

        # Delete other user
        self.assertEqual(admin_c.delete(f"/api/admin/users/{user['id']}").status_code, 200)
        self.assertEqual(admin_c.get(f"/api/admin/users/{user['id']}").status_code, 404)

    def test_registration_open_toggle(self):
        admin_c, _admin, _u_c, _u = self._make_admin_and_user()
        r = admin_c.put("/api/admin/settings", json={"registration_open": False, "announcement": "Maintenance soon"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertFalse(r.json()["registration_open"])
        try:
            closed = new_client().post(
                "/api/auth/register",
                json={"email": "blocked-reg@example.com", "password": STRONG_PASSWORD, "full_name": "Blocked"},
            )
            self.assertEqual(closed.status_code, 403, closed.text)
            self.assertEqual(closed.json()["error"]["code"], "registration_closed")
        finally:
            admin_c.put("/api/admin/settings", json={"registration_open": True, "announcement": ""})

    def test_cannot_demote_or_deactivate_self_if_last_admin(self):
        prev_db = db_core._holder.database
        try:
            fresh = db_core.configure_database("sqlite:///:memory:")
            migrations.migrate(fresh)
            c = new_client()
            admin = register_user(c, "solo-admin@example.com")["user"]
            self.assertEqual(c.patch(f"/api/admin/users/{admin['id']}", json={"role": "user"}).status_code, 409)
            self.assertEqual(c.patch(f"/api/admin/users/{admin['id']}", json={"is_active": False}).status_code, 409)
        finally:
            db_core._holder.database = prev_db


if __name__ == "__main__":
    unittest.main()
