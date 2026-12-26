"""Tests for matching engine, matching.user task, AI refinement fallback, and rematch endpoint."""
from __future__ import annotations

import unittest
from datetime import timedelta
from unittest.mock import patch

from tests.base import APITestCase
from app.db import iso, session_scope, utcnow
from app.integrations.base import NormalizedJob
from app.services import ai, jobs as jobs_svc, matching


class MatchingTest(APITestCase):
    def _setup_profile_and_jobs(self):
        with session_scope() as db:
            uid = self.user["id"]
            db.update_where(
                "candidate_profiles",
                {"user_id": uid},
                {"headline": "Senior Python Engineer", "years_experience": 7, "salary_expectation_min": 140000},
            )
            for skill in ("Python", "FastAPI", "PostgreSQL", "Docker", "AWS", "React"):
                db.insert("skills", {"user_id": uid, "name": skill, "category": "technical", "verified": True})
            db.update_where(
                "job_preferences",
                {"user_id": uid},
                {
                    "target_titles": ["Senior Python Engineer"],
                    "remote_preference": "remote",
                    "seniority_levels": ["senior"],
                    "min_salary": 140000,
                    "preferred_companies": ["DreamCorp"],
                },
            )
            db.update_where(
                "automation_settings",
                {"user_id": uid},
                {"notify_min_match_score": 75, "apply_mode": "approval"},
            )
            now = utcnow()
            good = NormalizedJob(
                external_id="m-good",
                title="Senior Python Engineer",
                company="DreamCorp",
                url="https://example.com/good",
                location="Remote (Worldwide)",
                remote_type="remote",
                seniority="senior",
                salary_min=160000,
                salary_max=200000,
                salary_currency="USD",
                posted_at=iso(now - timedelta(hours=6)),
                description="Python, FastAPI, PostgreSQL, Docker, AWS, Kubernetes.",
            )
            poor = NormalizedJob(
                external_id="m-poor",
                title="Junior PHP Accountant",
                company="Legacy LLC",
                url="https://example.com/poor",
                location="Miami, FL",
                remote_type="onsite",
                seniority="entry",
                salary_min=45000,
                salary_max=55000,
                salary_currency="USD",
                posted_at=iso(now - timedelta(days=25)),
                description="On-site PHP bookkeeping role.",
            )
            rows = jobs_svc.upsert_jobs(db, [good, poor], "remoteok")
            attached = jobs_svc.attach_jobs(db, uid, rows, "remoteok")
        return attached

    def test_matching_task_scores_notifies_once_and_queues_auto_apply(self) -> None:
        self._setup_profile_and_jobs()
        res1 = matching.run_matching_for_user(self.user["id"])
        self.assertEqual(res1["scored"], 2)
        self.assertEqual(res1["notified"], 1)

        # Running again does not duplicate job_match notifications.
        res2 = matching.run_matching_for_user(self.user["id"])
        self.assertEqual(res2["notified"], 0)

        with session_scope() as db:
            uid = self.user["id"]
            notifs = db.find("notifications", {"user_id": uid, "kind": "job_match"})
            self.assertEqual(len(notifs), 1)
            queued = db.find("tasks", {"user_id": uid, "kind": "apply.auto_queue"})
            self.assertGreaterEqual(len(queued), 1)

        # Check API ordering and rematch endpoint
        listed = self.client.get("/api/jobs?sort=score").json()["items"]
        self.assertEqual(listed[0]["job"]["company"], "DreamCorp")
        self.assertGreater(listed[0]["match_score"], listed[1]["match_score"])
        self.assertIn("keywords", listed[0]["match_breakdown"])
        self.assertTrue(listed[0]["match_reasons"])

        with patch.object(ai, "available", return_value=True), patch.object(
            ai,
            "complete_json",
            return_value={"score": 99, "summary": "AI refined strong fit", "reasons": ["Exact stack match"], "gaps": ["Kubernetes"]},
        ):
            rematched = self.client.post(f"/api/jobs/{listed[0]['id']}/rematch")
        self.assertEqual(rematched.status_code, 200)
        self.assertEqual(rematched.json()["match_engine"], "ai")
        self.assertEqual(rematched.json()["match_summary"], "AI refined strong fit")


if __name__ == "__main__":
    unittest.main()
