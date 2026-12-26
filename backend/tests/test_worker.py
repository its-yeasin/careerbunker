"""Tests for worker runner, leader-elected scheduler, discovery.tick, maintenance.cleanup, and CLI."""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from tests.base import APITestCase
from app import cli
from app.db import iso, session_scope, utcnow
from app.services import discovery, maintenance, system
from app.workers import runner


class WorkerAndCLITest(APITestCase):
    def test_scheduler_lock_and_tick_enqueues_jobs(self) -> None:
        with session_scope() as db:
            db.delete_where("locks", {"name": runner.SCHEDULER_LOCK_NAME})
            db.delete_where("system_settings", {"key": runner._LAST_REMINDERS_KEY})
            db.delete_where("system_settings", {"key": runner._LAST_MAINTENANCE_KEY})
            db.update_where("users", {"id": self.user["id"]}, {"timezone": "UTC"})
            db.update_where("automation_settings", {"user_id": self.user["id"]}, {"daily_digest": True, "digest_hour": 8, "last_digest_at": None})

            # Another owner holds a fresh lock -> our tick skips.
            self.assertTrue(runner._acquire_lock(db, runner.SCHEDULER_LOCK_NAME, 90, owner="other-worker"))
            self.assertFalse(runner._acquire_lock(db, runner.SCHEDULER_LOCK_NAME, 90, owner="me"))

        skipped = runner._scheduler_tick(now=datetime(2026, 12, 26, 8, 5, tzinfo=timezone.utc))
        self.assertEqual(skipped["discovery"], 0)

        with session_scope() as db:
            db.delete_where("locks", {"name": runner.SCHEDULER_LOCK_NAME})
            db.delete_where("tasks", {"dedupe_key": "scheduler:discovery.tick"})
            db.delete_where("tasks", {"dedupe_key": "scheduler:reminders.interviews"})
            db.delete_where("tasks", {"dedupe_key": "scheduler:maintenance.cleanup"})

        res = runner._scheduler_tick(now=datetime(2026, 12, 26, 8, 5, tzinfo=timezone.utc))
        self.assertEqual(res["discovery"], 1)
        self.assertEqual(res["reminders"], 1)
        self.assertEqual(res["maintenance"], 1)
        self.assertGreaterEqual(res["digests"], 1)

    def test_discovery_tick_respects_pause_and_maintenance(self) -> None:
        uid = self.user["id"]
        with session_scope() as db:
            db.delete_where("tasks", {"kind": "discovery.user"})
            db.update_where(
                "automation_settings",
                {"user_id": uid},
                {"discovery_enabled": True, "pause_until": iso(utcnow() + timedelta(hours=5)), "next_discovery_at": None, "last_discovery_at": None},
            )
            discovery.enqueue_due_users(db)
            self.assertEqual(db.count("tasks", {"kind": "discovery.user", "user_id": uid}), 0)

            db.delete_where("tasks", {"kind": "discovery.user"})
            db.update_where("automation_settings", {"user_id": uid}, {"pause_until": None})
            system.set_global_settings(db, {"maintenance_mode": True})
            self.assertEqual(discovery.enqueue_due_users(db), 0)
            self.assertEqual(db.count("tasks", {"kind": "discovery.user", "user_id": uid}), 0)

            system.set_global_settings(db, {"maintenance_mode": False})
            self.assertGreaterEqual(discovery.enqueue_due_users(db), 1)
            self.assertEqual(db.count("tasks", {"kind": "discovery.user", "user_id": uid}), 1)

    def test_maintenance_cleanup_and_seed_demo_jobs(self) -> None:
        old_ts = iso(utcnow() - timedelta(days=200))
        with session_scope() as db:
            db.insert("tasks", {"kind": "noop", "status": "succeeded", "run_at": old_ts, "updated_at": old_ts})
            db.execute("UPDATE tasks SET updated_at = ? WHERE kind = 'noop'", [old_ts])
            db.insert("jobs", {"source": "remoteok", "external_id": "expired-1", "fingerprint": "exp1", "url": "https://ex.com/1", "title": "Expired", "expires_at": old_ts, "is_active": True})
            db.insert("notifications", {"user_id": self.user["id"], "kind": "system", "title": "Old", "read_at": old_ts})
            db.insert("locks", {"name": "stale-lock", "owner": "x", "expires_at": old_ts})

        stats = maintenance.run_cleanup()
        self.assertGreaterEqual(stats["tasks_purged"], 1)
        self.assertGreaterEqual(stats["jobs_expired"], 1)
        self.assertGreaterEqual(stats["notifications_deleted"], 1)
        self.assertGreaterEqual(stats["locks_deleted"], 1)

        # CLI seed-demo-jobs works idempotently and includes email-apply examples
        rc = cli.main(["seed-demo-jobs", "--email", self.user["email"]])
        self.assertEqual(rc, 0)
        rc2 = cli.main(["seed-demo-jobs", "--email", self.user["email"]])
        self.assertEqual(rc2, 0)
        with session_scope() as db:
            email_jobs = db.all("SELECT id FROM jobs WHERE apply_email != ''")
            self.assertGreaterEqual(len(email_jobs), 2)
            ujs = db.find("user_jobs", {"user_id": self.user["id"]})
            self.assertGreaterEqual(len(ujs), 14)

        # run_once writes heartbeat
        runner.run_once(max_tasks=5)
        with session_scope() as db:
            hb = system.get_setting(db, "worker_heartbeat")
            self.assertIsInstance(hb, dict)
            self.assertIn("at", hb)


if __name__ == "__main__":
    unittest.main()
