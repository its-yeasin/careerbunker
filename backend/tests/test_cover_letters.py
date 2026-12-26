import unittest
from unittest.mock import patch

from app.db import session_scope
from app.services import plans
from tests.base import APITestCase, new_client, register_user


class CoverLetterTests(APITestCase):
    def _seed_job(self) -> dict:
        with session_scope() as db:
            return db.insert(
                "jobs",
                {
                    "source": "manual",
                    "external_id": f"job-cl-{self.user['id']}",
                    "fingerprint": f"fp-cl-{self.user['id']}",
                    "url": "https://example.com/jobs/cl",
                    "title": "Staff Backend Engineer",
                    "company": "Helios Labs",
                    "description": "Seeking expertise in Python, PostgreSQL, and Docker.",
                    "tags": ["python", "postgresql"],
                },
            )

    def test_generate_local_grounding_and_approve_and_export(self):
        job = self._seed_job()
        # Add one verified skill and one UNVERIFIED skill — unverified must NOT appear
        self.client.post("/api/profile/skills", json={"name": "Python", "verified": True})
        self.client.post("/api/profile/skills", json={"name": "UnverifiedRust", "verified": False})
        self.client.put("/api/profile", json={"full_name": "Elena Vance", "headline": "Backend Engineer"})
        self.client.post(
            "/api/profile/experiences",
            json={"company": "Solaris Inc", "title": "Senior Engineer", "highlights": ["Scaled API throughput 3x"], "verified": True},
        )
        self.client.post(
            "/api/profile/experiences",
            json={"company": "SecretUnverifiedCo", "title": "Fake Title", "verified": False},
        )

        r = self.client.post(
            "/api/cover-letters/generate",
            json={"job_id": job["id"], "tone": "confident", "length": "medium"},
        )
        self.assertEqual(r.status_code, 201, r.text)
        cl = r.json()
        self.assertEqual(cl["status"], "draft")
        self.assertEqual(cl["generated_by"], "local")
        self.assertIn("Helios Labs", cl["body"])
        self.assertIn("Python", cl["body"])
        self.assertIn("Solaris Inc", cl["body"])
        self.assertNotIn("UnverifiedRust", cl["body"])
        self.assertNotIn("SecretUnverifiedCo", cl["body"])

        # List enrichment
        lst = self.client.get("/api/cover-letters")
        self.assertEqual(lst.status_code, 200)
        item = next(i for i in lst.json()["items"] if i["id"] == cl["id"])
        self.assertEqual(item["company"], "Helios Labs")
        self.assertEqual(item["role_title"], "Staff Backend Engineer")
        self.assertTrue(item["excerpt"])

        # Approve
        app_r = self.client.post(f"/api/cover-letters/{cl['id']}/approve")
        self.assertEqual(app_r.status_code, 200)
        self.assertEqual(app_r.json()["status"], "approved")

        # Export formats
        r_pdf = self.client.get(f"/api/cover-letters/{cl['id']}/export", params={"format": "pdf"})
        self.assertEqual(r_pdf.status_code, 200)
        self.assertTrue(r_pdf.content.startswith(b"%PDF-1.4"))
        self.assertEqual(self.client.get(f"/api/cover-letters/{cl['id']}/export", params={"format": "docx"}).status_code, 200)
        r_txt = self.client.get(f"/api/cover-letters/{cl['id']}/export", params={"format": "txt"})
        self.assertEqual(r_txt.status_code, 200)
        self.assertIn(b"Elena Vance", r_txt.content)

        # Cross-tenant isolation
        other = new_client()
        register_user(other)
        self.assertEqual(other.get(f"/api/cover-letters/{cl['id']}").status_code, 404)
        self.assertEqual(other.post(f"/api/cover-letters/{cl['id']}/approve").status_code, 404)
        self.assertEqual(other.delete(f"/api/cover-letters/{cl['id']}").status_code, 404)

    def test_template_placeholders(self):
        job = self._seed_job()
        self.client.put("/api/profile", json={"full_name": "Omar Ali"})
        self.client.post("/api/profile/skills", json={"name": "PostgreSQL", "verified": True})

        tpl = self.client.post(
            "/api/cover-letters",
            json={
                "title": "My Template",
                "is_template": True,
                "body": "Dear {{hiring_manager}},\nI want to join {{company}} as {{role}} using {{top_skills}}.\n- {{name}}",
            },
        )
        self.assertEqual(tpl.status_code, 201, tpl.text)
        gen = self.client.post(
            "/api/cover-letters/generate",
            json={"job_id": job["id"], "template_id": tpl.json()["id"]},
        )
        self.assertEqual(gen.status_code, 201, gen.text)
        body = gen.json()["body"]
        self.assertEqual(gen.json()["generated_by"], "template")
        self.assertIn("Dear Hiring Team,", body)
        self.assertIn("Helios Labs", body)
        self.assertIn("Staff Backend Engineer", body)
        self.assertIn("PostgreSQL", body)
        self.assertIn("Omar Ali", body)

    def test_ai_generation_consumes_usage_counter(self):
        job = self._seed_job()
        with patch("app.services.ai.available", return_value=True), patch(
            "app.services.ai.complete",
            return_value="Dear Hiring Team,\nAI-drafted letter grounded on facts.",
        ):
            r = self.client.post("/api/cover-letters/generate", json={"job_id": job["id"]})
            self.assertEqual(r.status_code, 201, r.text)
            self.assertEqual(r.json()["generated_by"], "ai")
        with session_scope() as db:
            self.assertEqual(plans.usage(db, self.user["id"], "ai_generations", "day"), 1)


if __name__ == "__main__":
    unittest.main()
