"""Tests for jobs service and /api/jobs routes."""
from __future__ import annotations

import json
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from tests.base import APITestCase, new_client, register_user
from app.core import http
from app.db import iso, session_scope, utcnow
from app.integrations.base import NormalizedJob
from app.services import jobs as jobs_svc

FIXTURES = Path(__file__).parent / "fixtures"


class JobsAPITest(APITestCase):
    def _seed_jobs(self) -> list[dict]:
        now = utcnow()
        items = [
            NormalizedJob(
                external_id="j-1",
                title="Senior Python Engineer",
                company="Acme Cloud",
                url="https://example.com/j1",
                location="Remote (Worldwide)",
                remote_type="remote",
                salary_min=150000,
                salary_max=190000,
                salary_currency="USD",
                tags=["Python", "FastAPI"],
                posted_at=iso(now - timedelta(days=1)),
                description="<p>Python FastAPI PostgreSQL Docker AWS role.</p><script>bad()</script>",
            ),
            NormalizedJob(
                external_id="j-2",
                title="Junior PHP Developer",
                company="BlockedCo",
                url="https://example.com/j2",
                location="Berlin, Germany",
                remote_type="onsite",
                tags=["PHP"],
                posted_at=iso(now - timedelta(days=2)),
                description="PHP Laravel legacy app.",
            ),
            NormalizedJob(
                external_id="j-3",
                title="Very Old Role",
                company="Ancient Corp",
                url="https://example.com/j3",
                location="Remote",
                remote_type="remote",
                posted_at=iso(now - timedelta(days=90)),
                description="Old listing outside max_job_age_days.",
            ),
        ]
        with session_scope() as db:
            db.update_where("job_preferences", {"user_id": self.user["id"]}, {"excluded_companies": ["BlockedCo"], "max_job_age_days": 30})
            rows = jobs_svc.upsert_jobs(db, items, "remoteok")
            attached = jobs_svc.attach_to_user(db, self.user["id"], rows, "remoteok")
            # Duplicate attachment across source with same fingerprint should be skipped.
            dup = jobs_svc.upsert_jobs(
                db,
                [NormalizedJob(external_id="dup-1", title="Senior Python Engineer", company="Acme Cloud Inc.", url="https://other.example/j1", location="Anywhere")],
                "remotive",
            )
            dup_attached = jobs_svc.attach_to_user(db, self.user["id"], dup, "remotive")
        self.assertEqual(attached, 1)
        self.assertEqual(dup_attached, 0)
        return rows

    def test_list_facets_stats_detail_patch_and_isolation(self) -> None:
        self._seed_jobs()

        res = self.client.get("/api/jobs?view=discovery&sort=score")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["total"], 1)
        item = body["items"][0]
        self.assertEqual(item["job"]["source_name"], "Remote OK")
        self.assertNotIn("description_html", item["job"])
        uj_id = item["id"]

        # Facets & stats
        facets = self.client.get("/api/jobs/facets")
        self.assertEqual(facets.status_code, 200)
        self.assertEqual(facets.json()["counts"]["new"], 1)
        self.assertEqual(facets.json()["sources"][0]["key"], "remoteok")

        stats = self.client.get("/api/jobs/stats")
        self.assertEqual(stats.status_code, 200)
        self.assertEqual(stats.json()["total"], 1)
        self.assertEqual(len(stats.json()["trend"]), 14)

        # Detail marks new -> viewed and includes sanitized description_html
        detail = self.client.get(f"/api/jobs/{uj_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["status"], "viewed")
        self.assertNotIn("<script", detail.json()["job"]["description_html"].lower())

        # Patch status, labels, priority, notes
        patched = self.client.patch(
            f"/api/jobs/{uj_id}",
            json={"status": "shortlisted", "priority": "high", "labels": ["dream"], "notes": "Great fit"},
        )
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.json()["status"], "shortlisted")
        self.assertIsNotNone(patched.json()["saved_at"])
        self.assertEqual(patched.json()["labels"], ["dream"])

        # Label filter works
        filtered = self.client.get("/api/jobs?view=saved&label=dream")
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(filtered.json()["total"], 1)

        # Bulk dismiss & restore
        bulk = self.client.post("/api/jobs/bulk", json={"ids": [uj_id], "action": "dismiss"})
        self.assertEqual(bulk.status_code, 200)
        self.assertEqual(bulk.json()["updated"], 1)
        self.assertEqual(self.client.get("/api/jobs?view=discovery").json()["total"], 0)
        self.assertEqual(self.client.get("/api/jobs?view=dismissed").json()["total"], 1)
        self.client.post("/api/jobs/bulk", json={"ids": [uj_id], "action": "restore"})
        self.assertEqual(self.client.get("/api/jobs?view=discovery").json()["total"], 1)

        # Multi-tenant isolation: another user cannot access uj_id
        other = new_client()
        register_user(other)
        self.assertEqual(other.get(f"/api/jobs/{uj_id}").status_code, 404)
        self.assertEqual(other.patch(f"/api/jobs/{uj_id}", json={"status": "dismissed"}).status_code, 404)

    def test_import_ats_jsonld_and_blocked_sources(self) -> None:
        # Greenhouse URL resolves via API
        gh_job = json.loads((FIXTURES / "greenhouse.json").read_text())["jobs"][0]
        with patch.object(http, "get_json", return_value=gh_job):
            r = self.client.post("/api/jobs/import", json={"url": "https://boards.greenhouse.io/acme/jobs/555001"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["job"]["source"], "greenhouse")
        self.assertEqual(r.json()["job"]["apply_method"], "ats")

        # Generic URL resolves via JSON-LD respecting robots.txt
        html_doc = (FIXTURES / "career_page.html").read_text()
        with patch.object(http, "get_text", return_value=html_doc) as mock_get:
            r2 = self.client.post("/api/jobs/import", json={"url": "https://meridian.example/careers/mer-77"})
        self.assertEqual(r2.status_code, 200, r2.text)
        mock_get.assert_called_once_with("https://meridian.example/careers/mer-77", respect_robots=True)
        self.assertEqual(r2.json()["job"]["company"], "Meridian Security")

        # LinkedIn URL without manual fields is refused (no scraping)
        r3 = self.client.post("/api/jobs/import", json={"url": "https://www.linkedin.com/jobs/view/123456"})
        self.assertEqual(r3.status_code, 400)
        self.assertEqual(r3.json()["error"]["code"], "scraping_not_allowed")

        # LinkedIn URL WITH manual fields succeeds as assisted manual import
        r4 = self.client.post(
            "/api/jobs/import",
            json={
                "url": "https://www.linkedin.com/jobs/view/123456",
                "title": "Lead Platform Engineer",
                "company": "ManualCo",
                "description": "Python and Kubernetes platform role.",
                "apply_email": "jobs@manualco.example",
            },
        )
        self.assertEqual(r4.status_code, 200, r4.text)
        self.assertEqual(r4.json()["job"]["source"], "linkedin")
        self.assertEqual(r4.json()["job"]["apply_method"], "email")
        self.assertEqual(r4.json()["job"]["apply_email"], "jobs@manualco.example")


if __name__ == "__main__":
    unittest.main()
