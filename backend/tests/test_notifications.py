import unittest

from app.db import session_scope
from app.services import activity, mailer, notifications
from app.workers import queue
from tests.base import APITestCase, new_client, register_user


class NotificationsAndActivityTests(APITestCase):
    def test_notifications_unread_read_all_test_and_isolation(self):
        with session_scope() as db:
            prefs = notifications.get_automation_settings(db, self.user["id"])
            db.update("automation_settings", prefs["id"], {"notify_email": True}, user_id=self.user["id"])

        before_outbox = len(mailer.OUTBOX)
        t = self.client.post("/api/notifications/test")
        self.assertEqual(t.status_code, 200, t.text)
        self.assertTrue(t.json()["ok"])
        self.assertIn("in_app", t.json()["channels"])
        self.assertIn("email", t.json()["channels"])
        queue.run_pending()
        self.assertGreaterEqual(len(mailer.OUTBOX), before_outbox + 1)

        nid = t.json()["notification_id"]
        cnt = self.client.get("/api/notifications/unread-count")
        self.assertEqual(cnt.status_code, 200)
        self.assertEqual(cnt.json()["count"], 1)

        # Cross-tenant cannot read/delete
        other = new_client()
        register_user(other)
        self.assertEqual(other.post(f"/api/notifications/{nid}/read").status_code, 404)
        self.assertEqual(other.delete(f"/api/notifications/{nid}").status_code, 404)

        self.assertEqual(self.client.post(f"/api/notifications/{nid}/read").status_code, 200)
        self.assertEqual(self.client.get("/api/notifications/unread-count").json()["count"], 0)

        with session_scope() as db:
            notifications.notify(db, self.user["id"], kind="system", title="Two")
            notifications.notify(db, self.user["id"], kind="job_match", title="Three")
        self.assertEqual(self.client.get("/api/notifications/unread-count").json()["count"], 2)

        ra = self.client.post("/api/notifications/read-all")
        self.assertEqual(ra.status_code, 200)
        self.assertEqual(ra.json()["count"], 2)
        self.assertEqual(self.client.get("/api/notifications/unread-count").json()["count"], 0)

        self.assertEqual(self.client.delete(f"/api/notifications/{nid}").status_code, 200)

    def test_digest_task_sends_branded_email_and_updates_last_digest(self):
        with session_scope() as db:
            prefs = notifications.get_automation_settings(db, self.user["id"])
            db.update("automation_settings", prefs["id"], {"daily_digest": True, "notify_email": True}, user_id=self.user["id"])

        before = len(mailer.OUTBOX)
        with session_scope() as db:
            queue.enqueue(db, "digest.user", {"user_id": self.user["id"], "force": True}, user_id=self.user["id"])
        queue.run_pending()
        self.assertEqual(len(mailer.OUTBOX), before + 1)
        html = mailer.OUTBOX[-1].get_body(("html",)).get_content()
        self.assertIn("CAREERBUNKER", html)
        with session_scope() as db:
            prefs = notifications.get_automation_settings(db, self.user["id"])
            self.assertIsNotNone(prefs["last_digest_at"])

    def test_activity_categories_filters_and_isolation(self):
        with session_scope() as db:
            activity.record(db, user_id=self.user["id"], category="discovery", action="sync", message="Found 42 remote roles", level="info", run_id="run-1")
            activity.record(db, user_id=self.user["id"], category="error", action="boom", message="Timeout happened", level="error", run_id="run-2")

        cats = self.client.get("/api/activity/categories")
        self.assertEqual(cats.status_code, 200)
        self.assertIn("discovery", cats.json()["items"])

        filt = self.client.get("/api/activity?category=discovery&q=remote&run_id=run-1").json()
        self.assertEqual(filt["total"], 1)
        self.assertEqual(filt["items"][0]["action"], "sync")

        other = new_client()
        register_user(other)
        other_act = other.get("/api/activity?run_id=run-1").json()
        self.assertEqual(other_act["total"], 0)


if __name__ == "__main__":
    unittest.main()
