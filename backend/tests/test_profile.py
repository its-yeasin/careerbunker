import unittest

from app.db import session_scope
from app.services import resume_render
from tests.base import APITestCase, new_client, register_user

SAMPLE_RESUME_TEXT = """Maya Rahman
Senior Backend Engineer
maya.rahman@example.com | +1 415 555 0199 | Austin, TX
https://linkedin.com/in/mayarahman | https://github.com/mayarahman | https://mayarahman.dev

SUMMARY
Distributed systems engineer with 6+ years of experience designing Python and PostgreSQL platforms.

EXPERIENCE
Senior Backend Engineer | Northstar Labs | Remote
Jan 2022 – Present
- Built FastAPI microservices serving 4M daily requests with 99.95% uptime.
- Reduced PostgreSQL query latency by 45% through indexing and caching.

Backend Engineer — Harbor Cloud
03/2019 - Dec 2021
- Maintained Docker and Kubernetes deployment pipelines on AWS.

EDUCATION
B.S. in Computer Science | University of Texas at Austin | 2015 - 2019 | GPA: 3.85/4.0

SKILLS
Languages: Python, SQL, Go
Cloud & DevOps: Docker, Kubernetes, AWS
Frameworks: FastAPI, Django

PROJECTS
PulseQueue | https://github.com/mayarahman/pulsequeue
Lightweight durable task queue written in Python and PostgreSQL.

CERTIFICATIONS
AWS Certified Solutions Architect — Amazon Web Services (2023)

LANGUAGES
English (Native), Bengali (Fluent)
"""


class MetaAndProfileTests(APITestCase):
    def test_meta_public_contract(self):
        c = new_client()
        r = c.get("/api/meta")
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        self.assertEqual(data["app_name"], "CareerBunker")
        self.assertIn("tagline", data)
        self.assertIn("ai", data)
        self.assertIn("plans", data)
        self.assertGreaterEqual(len(data["plans"]), 3)
        self.assertIsInstance(data["sources_count"], int)
        self.assertGreaterEqual(data["sources_count"], 18)

    def test_profile_put_auto_verify_and_keep_unverified(self):
        r = self.client.put("/api/profile", json={"phone": "+1 415 555 0100", "location": "Austin, TX"})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        self.assertEqual(data["profile"]["phone"], "+1 415 555 0100")
        self.assertTrue(data["profile"]["verified_fields"].get("phone"))
        self.assertTrue(data["profile"]["verified_fields"].get("location"))
        self.assertEqual(data["profile"]["completeness"], data["completeness"]["score"])

        # With _keep_unverified=True, edited field is NOT marked verified
        r2 = self.client.put("/api/profile", json={"headline": "Staff Engineer", "_keep_unverified": True})
        self.assertEqual(r2.status_code, 200, r2.text)
        d2 = r2.json()
        self.assertEqual(d2["profile"]["headline"], "Staff Engineer")
        self.assertFalse(d2["profile"]["verified_fields"].get("headline"))

        # Explicit verify endpoint verifies headline
        rv = self.client.post("/api/profile/verify", json={"section": "profile", "fields": ["headline"]})
        self.assertEqual(rv.status_code, 200, rv.text)
        self.assertTrue(rv.json()["profile"]["verified_fields"].get("headline"))

    def test_section_crud_reorder_verify_and_isolation(self):
        # User-created item defaults verified=True
        e1 = self.client.post(
            "/api/profile/experiences",
            json={"company": "Acme", "title": "Engineer", "start_date": "2020-01-01", "highlights": ["Shipped API"]},
        )
        self.assertEqual(e1.status_code, 201, e1.text)
        exp1 = e1.json()
        self.assertTrue(exp1["verified"])

        # Passing verified=False explicitly is respected
        e2 = self.client.post(
            "/api/profile/experiences",
            json={"company": "Beta", "title": "Dev", "verified": False},
        )
        self.assertEqual(e2.status_code, 201, e2.text)
        exp2 = e2.json()
        self.assertFalse(exp2["verified"])

        # Reorder
        ro = self.client.post("/api/profile/experiences/reorder", json={"ids": [exp2["id"], exp1["id"]]})
        self.assertEqual(ro.status_code, 200)
        exps = self.client.get("/api/profile").json()["experiences"]
        self.assertEqual([e["id"] for e in exps], [exp2["id"], exp1["id"]])

        # Cross-tenant isolation: another user gets 404 on update/delete
        other = new_client()
        register_user(other)
        self.assertEqual(other.put(f"/api/profile/experiences/{exp1['id']}", json={"title": "Hacked"}).status_code, 404)
        self.assertEqual(other.delete(f"/api/profile/experiences/{exp1['id']}").status_code, 404)

        # Verify section item
        vr = self.client.post("/api/profile/verify", json={"section": "experiences", "ids": [exp2["id"]]})
        self.assertEqual(vr.status_code, 200)
        by_id = {e["id"]: e for e in vr.json()["experiences"]}
        self.assertTrue(by_id[exp2["id"]]["verified"])

        # Update & delete
        up = self.client.put(f"/api/profile/experiences/{exp1['id']}", json={"title": "Senior Engineer"})
        self.assertEqual(up.status_code, 200)
        self.assertEqual(up.json()["title"], "Senior Engineer")
        dl = self.client.delete(f"/api/profile/experiences/{exp1['id']}")
        self.assertEqual(dl.status_code, 200)
        self.assertTrue(dl.json()["ok"])

        # Invalid section returns 404
        self.assertEqual(self.client.post("/api/profile/unknown", json={"name": "x"}).status_code, 404)

    def test_resume_import_json_and_apply_unverified(self):
        r = self.client.post("/api/profile/import", json={"text": SAMPLE_RESUME_TEXT})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        self.assertIsNone(data["file_id"])
        self.assertEqual(data["engine"], "local")
        parsed = data["parsed"]
        self.assertEqual(parsed["full_name"], "Maya Rahman")
        self.assertEqual(parsed["email"], "maya.rahman@example.com")
        self.assertGreaterEqual(len(parsed["experiences"]), 2)
        self.assertGreaterEqual(len(parsed["skills"]), 5)

        apply_r = self.client.post(
            "/api/profile/import/apply",
            json={"parsed": parsed, "mode": "replace", "create_resume": True},
        )
        self.assertEqual(apply_r.status_code, 200, apply_r.text)
        applied = apply_r.json()
        self.assertIsNotNone(applied["resume_id"])
        prof = applied["profile"]
        self.assertEqual(prof["profile"]["source"], "resume_import")
        self.assertTrue(all(not e["verified"] for e in prof["experiences"]))
        self.assertTrue(all(not s["verified"] for s in prof["skills"]))
        self.assertTrue(all(not e["verified"] for e in prof["educations"]))
        self.assertGreater(prof["completeness"]["unverified_count"], 0)
        # Completeness persisted
        with session_scope() as db:
            row = db.find_one("candidate_profiles", {"user_id": self.user["id"]})
            self.assertEqual(row["completeness"], prof["completeness"]["score"])

    def test_resume_import_multipart_pdf_and_docx(self):
        sample_content = {
            "basics": {
                "name": "Tariq Hasan",
                "headline": "Full Stack Engineer",
                "email": "tariq@example.com",
                "phone": "+1 650 555 0144",
                "location": "Remote",
                "linkedin": "https://linkedin.com/in/tariqhasan",
                "github": "https://github.com/tariqhasan",
                "website": "",
            },
            "summary": "Full stack engineer building TypeScript and Python products.",
            "skills": [{"group": "Languages", "items": ["Python", "TypeScript", "SQL"]}],
            "experience": [
                {
                    "title": "Senior Engineer",
                    "company": "Orbit Tech",
                    "location": "Remote",
                    "start": "2021-01",
                    "end": "",
                    "current": True,
                    "bullets": ["Led migration to FastAPI and React."],
                }
            ],
            "education": [{"degree": "B.S.", "field": "Computer Science", "institution": "State University", "start": "2016", "end": "2020", "grade": ""}],
            "projects": [],
            "certifications": [],
            "sections_order": ["summary", "skills", "experience", "education"],
            "hidden_sections": [],
        }
        pdf_bytes, pdf_ctype, _ = resume_render.render(sample_content, "bunker", "pdf")
        r_pdf = self.client.post(
            "/api/profile/import",
            files={"file": ("tariq.pdf", pdf_bytes, pdf_ctype)},
        )
        self.assertEqual(r_pdf.status_code, 200, r_pdf.text)
        self.assertIsNotNone(r_pdf.json()["file_id"])
        self.assertEqual(r_pdf.json()["parsed"]["email"], "tariq@example.com")

        docx_bytes, docx_ctype, _ = resume_render.render(sample_content, "classic", "docx")
        r_docx = self.client.post(
            "/api/profile/import",
            files={"file": ("tariq.docx", docx_bytes, docx_ctype)},
        )
        self.assertEqual(r_docx.status_code, 200, r_docx.text)
        self.assertEqual(r_docx.json()["parsed"]["full_name"], "Tariq Hasan")

        # Reject unsupported extension
        bad = self.client.post(
            "/api/profile/import",
            files={"file": ("resume.exe", b"MZbinary", "application/octet-stream")},
        )
        self.assertEqual(bad.status_code, 400)

    def test_preferences_update_enqueues_deduped_matching_task(self):
        r0 = self.client.get("/api/preferences")
        self.assertEqual(r0.status_code, 200, r0.text)
        r1 = self.client.put(
            "/api/preferences",
            json={"target_titles": ["Backend Engineer"], "remote_preference": "remote", "min_match_score": 70},
        )
        self.assertEqual(r1.status_code, 200, r1.text)
        self.assertEqual(r1.json()["min_match_score"], 70)

        # Second update should be deduped while queued
        r2 = self.client.put("/api/preferences", json={"min_match_score": 75})
        self.assertEqual(r2.status_code, 200)
        with session_scope() as db:
            tasks = db.find("tasks", {"dedupe_key": f"matching:{self.user['id']}", "status": "queued"})
            self.assertEqual(len(tasks), 1)

        # Invalid remote preference
        bad = self.client.put("/api/preferences", json={"remote_preference": "teleport"})
        self.assertEqual(bad.status_code, 400)

    def test_cli_import_resume(self):
        import io, json, tempfile
        from contextlib import redirect_stdout
        from pathlib import Path
        from app import cli

        synthetic = (
            "Jordan Lee\n"
            "Full-Stack Engineer\n"
            "jordan.lee@example.com | +1 555 234 5678 | Remote\n\n"
            "SELECTED PROJECTS\n"
            "PulseBoard | Full-Stack\n"
            "pulseboard.example.com\n"
            "Tech: React, TypeScript, PostgreSQL\n"
            "• Built dashboards for SaaS metrics.\n\n"
            "EDUCATION\n"
            "BBA in Finance\n"
            "Currently Pursuing\n"
            "Midwest College\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tf:
            tf.write(synthetic)
            tf_path = Path(tf.name)
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["import-resume", "--email", self.user["email"], "--file", str(tf_path), "--mode", "replace"])
            self.assertEqual(rc, 0)
            summary = json.loads(buf.getvalue())
            self.assertEqual(summary["counts"]["projects"], 1)
            self.assertEqual(summary["counts"]["educations"], 1)
            self.assertIsNotNone(summary["resume_id"])

            prof = self.client.get("/api/profile").json()
            self.assertEqual(prof["profile"]["source"], "resume_import")
            self.assertEqual(prof["projects"][0]["role"], "Full-Stack")
            self.assertFalse(prof["projects"][0]["verified"])
            self.assertEqual(prof["educations"][0]["description"], "Currently Pursuing")
            self.assertFalse(prof["educations"][0]["verified"])
        finally:
            tf_path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
