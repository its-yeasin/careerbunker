import unittest
from datetime import timedelta

from app.db import iso, session_scope, utcnow
from tests.base import APITestCase


class DashboardTests(APITestCase):
    def test_overview_shape_and_counts(self):
        uid = self.user["id"]
        with session_scope() as db:
            job = db.insert(
                "jobs",
                {
                    "source": "remoteok",
                    "external_id": f"dash-{uid}",
                    "fingerprint": f"fp-{uid}",
                    "url": "https://example.com/j/1",
                    "title": "AI Engineer",
                    "company": "Neural Inc",
                    "remote_type": "remote",
                },
            )
            db.insert("user_jobs", {"user_id": uid, "job_id": job["id"], "match_score": 88, "status": "new"})
            app = db.insert(
                "applications",
                {"user_id": uid, "job_id": job["id"], "company": "Neural Inc", "role_title": "AI Engineer", "status": "submitted", "submitted_at": iso(utcnow())},
            )
            db.insert(
                "interviews",
                {"user_id": uid, "application_id": app["id"], "round_name": "Intro", "outcome": "pending", "scheduled_at": iso(utcnow() + timedelta(days=1))},
            )

        r = self.client.get("/api/dashboard/overview")
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        for key in (
            "stats",
            "pipeline",
            "top_matches",
            "upcoming_interviews",
            "recent_activity",
            "discovery_trend",
            "applications_trend",
            "automation",
            "profile_completeness",
            "setup_checklist",
        ):
            self.assertIn(key, data)
        self.assertEqual(data["stats"]["jobs_discovered"], 1)
        self.assertEqual(data["stats"]["applications_total"], 1)
        self.assertEqual(data["stats"]["submitted_30d"], 1)
        self.assertEqual(data["stats"]["interviews_upcoming"], 1)
        self.assertEqual(len(data["discovery_trend"]), 14)
        self.assertEqual(len(data["applications_trend"]), 14)
        self.assertEqual(len(data["setup_checklist"]), 7)
        self.assertEqual(len(data["top_matches"]), 1)
        self.assertEqual(len(data["upcoming_interviews"]), 1)
        self.assertIn("worker", data["automation"])


if __name__ == "__main__":
    unittest.main()
