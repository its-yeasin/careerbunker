"""Tests for /api/automation routes and validation rules."""
from __future__ import annotations

import unittest

from tests.base import APITestCase, new_client, register_user
from app.db import now_iso, session_scope
from app.services import system


class AutomationTest(APITestCase):
    def test_settings_validation_and_auto_acknowledgement(self) -> None:
        # Use a non-admin user so plan limits are enforced deterministically.
        client = new_client()
        register_user(client)

        got = client.get("/api/automation/settings")
        self.assertEqual(got.status_code, 200)
        self.assertIn("plan_limits", got.json())

        # Switching to auto without acknowledge_auto_apply fails
        fail_ack = client.put("/api/automation/settings", json={"apply_mode": "auto"})
        self.assertEqual(fail_ack.status_code, 400)
        self.assertEqual(fail_ack.json()["error"]["code"], "acknowledgement_required")

        # Switching to auto WITH acknowledgement succeeds when global enabled
        ok_auto = client.put("/api/automation/settings", json={"apply_mode": "auto", "acknowledge_auto_apply": True})
        self.assertEqual(ok_auto.status_code, 200)
        self.assertEqual(ok_auto.json()["apply_mode"], "auto")

        # Disabling global_auto_apply_enabled blocks auto mode
        with session_scope() as db:
            system.set_global_settings(db, {"global_auto_apply_enabled": False})
        try:
            client.put("/api/automation/settings", json={"apply_mode": "approval"})
            blocked = client.put("/api/automation/settings", json={"apply_mode": "auto", "acknowledge_auto_apply": True})
            self.assertEqual(blocked.status_code, 403)
            self.assertEqual(blocked.json()["error"]["code"], "auto_apply_disabled")
        finally:
            with session_scope() as db:
                system.set_global_settings(db, {"global_auto_apply_enabled": True})

        # Plan min interval and daily cap enforced
        bad_int = client.put("/api/automation/settings", json={"discovery_interval_minutes": 10})
        self.assertEqual(bad_int.status_code, 422)
        bad_cap = client.put("/api/automation/settings", json={"daily_application_cap": 999})
        self.assertEqual(bad_cap.status_code, 422)

    def test_status_pause_resume_run_and_runs_list(self) -> None:
        with session_scope() as db:
            system.set_setting(db, "worker_heartbeat", {"worker_id": "test", "at": now_iso()})
            db.insert("automation_runs", {"user_id": self.user["id"], "kind": "discovery", "trigger": "manual", "status": "succeeded", "stats": {"new_jobs": 3}})

        st = self.client.get("/api/automation/status")
        self.assertEqual(st.status_code, 200)
        self.assertFalse(st.json()["paused"])
        self.assertTrue(st.json()["worker"]["alive"])

        paused = self.client.post("/api/automation/pause", json={"hours": 12})
        self.assertEqual(paused.status_code, 200)
        self.assertTrue(paused.json()["paused"])
        self.assertIsNotNone(paused.json()["pause_until"])

        indef = self.client.post("/api/automation/pause", json={"hours": None})
        self.assertTrue(indef.json()["paused"])

        resumed = self.client.post("/api/automation/resume")
        self.assertEqual(resumed.status_code, 200)
        self.assertFalse(resumed.json()["paused"])

        run_resp = self.client.post("/api/automation/run", json={"kind": "matching"})
        self.assertEqual(run_resp.status_code, 200)
        self.assertIsNotNone(run_resp.json()["task_id"])

        runs = self.client.get("/api/automation/runs?kind=discovery")
        self.assertEqual(runs.status_code, 200)
        self.assertGreaterEqual(runs.json()["total"], 1)


if __name__ == "__main__":
    unittest.main()
