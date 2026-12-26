import io
import unittest
import zipfile

from app.db import session_scope
from app.services import resume_parser
from tests.base import APITestCase, new_client, register_user


class ResumeTests(APITestCase):
    def _seed_job(self) -> dict:
        with session_scope() as db:
            return db.insert(
                "jobs",
                {
                    "source": "manual",
                    "external_id": f"job-res-{self.user['id']}",
                    "fingerprint": f"fp-res-{self.user['id']}",
                    "url": "https://example.com/jobs/1",
                    "title": "Senior Python FastAPI Engineer",
                    "company": "Rocket Systems",
                    "description": "Looking for Python, FastAPI, PostgreSQL, Docker, and Kubernetes experience.",
                    "tags": ["python", "fastapi", "kubernetes"],
                },
            )

    def _base_content(self) -> dict:
        return {
            "basics": {
                "name": "Dev Operator",
                "headline": "Backend Engineer",
                "email": "dev@example.com",
                "phone": "+1 415 555 0101",
                "location": "San Francisco, CA",
                "website": "",
                "linkedin": "https://linkedin.com/in/devop",
                "github": "https://github.com/devop",
            },
            "summary": "Backend engineer focused on APIs, relational databases, and scalable services.",
            "skills": [
                {"group": "Tools", "items": ["Jira", "Slack"]},
                {"group": "Languages", "items": ["Ruby", "Python", "JavaScript"]},
                {"group": "Cloud", "items": ["Heroku", "Docker"]},
            ],
            "experience": [
                {
                    "company": "Alpha Corp",
                    "title": "Backend Engineer",
                    "location": "Remote",
                    "start": "2022-01",
                    "end": "",
                    "current": True,
                    "bullets": [
                        "Organized weekly sprint planning ceremonies for 6 developers.",
                        "Built Python FastAPI microservices backed by PostgreSQL reducing latency by 40%.",
                        "Deployed Docker workloads handling 2M requests per day.",
                    ],
                }
            ],
            "education": [{"institution": "MIT", "degree": "B.S.", "field": "CS", "start": "2016", "end": "2020", "grade": ""}],
            "projects": [],
            "certifications": [],
            "sections_order": ["summary", "skills", "experience", "projects", "education", "certifications"],
            "hidden_sections": [],
        }

    def test_templates_and_crud_and_isolation(self):
        tpls = self.client.get("/api/resumes/templates")
        self.assertEqual(tpls.status_code, 200)
        keys = [t["key"] for t in tpls.json()["items"]]
        self.assertEqual(keys, ["bunker", "classic", "compact"])

        created = self.client.post("/api/resumes", json={"title": "Primary Resume", "content": self._base_content()})
        self.assertEqual(created.status_code, 201, created.text)
        rid = created.json()["id"]
        self.assertTrue(created.json()["is_default"])
        self.assertIsInstance(created.json()["ats_score"], int)

        listed = self.client.get("/api/resumes")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()["items"]), 1)

        # Cross-tenant 404
        other = new_client()
        register_user(other)
        self.assertEqual(other.get(f"/api/resumes/{rid}").status_code, 404)
        self.assertEqual(other.put(f"/api/resumes/{rid}", json={"title": "X"}).status_code, 404)
        self.assertEqual(other.delete(f"/api/resumes/{rid}").status_code, 404)

        # Duplicate & set default
        dup = self.client.post(f"/api/resumes/{rid}/duplicate")
        self.assertEqual(dup.status_code, 201, dup.text)
        dup_id = dup.json()["id"]
        self.assertFalse(dup.json()["is_default"])

        sd = self.client.post(f"/api/resumes/{dup_id}/default")
        self.assertEqual(sd.status_code, 200)
        self.assertTrue(sd.json()["is_default"])
        self.assertFalse(self.client.get(f"/api/resumes/{rid}").json()["is_default"])

        # Update & sync-profile preserving sections_order
        custom_order = ["experience", "skills", "summary", "projects", "education", "certifications"]
        c_mod = self._base_content()
        c_mod["sections_order"] = custom_order
        self.client.put(f"/api/resumes/{rid}", json={"title": "Updated", "content": c_mod})
        self.client.put("/api/profile", json={"full_name": "Synced Name", "headline": "Principal Engineer"})
        synced = self.client.post(f"/api/resumes/{rid}/sync-profile")
        self.assertEqual(synced.status_code, 200)
        self.assertEqual(synced.json()["content"]["basics"]["name"], "Synced Name")
        self.assertEqual(synced.json()["content"]["sections_order"], custom_order)

        self.assertEqual(self.client.delete(f"/api/resumes/{dup_id}").status_code, 200)

    def test_plan_limit_enforced_for_free_user(self):
        # First registered account may be admin; register a guaranteed regular free user
        free_client = new_client()
        reg = register_user(free_client)
        self.assertEqual(reg["user"]["role"], "user")
        self.assertEqual(reg["user"]["plan"], "free")
        for i in range(3):
            r = free_client.post("/api/resumes", json={"title": f"Resume {i}"})
            self.assertEqual(r.status_code, 201, r.text)
        over = free_client.post("/api/resumes", json={"title": "Resume 4"})
        self.assertEqual(over.status_code, 402, over.text)
        self.assertEqual(over.json()["error"]["code"], "plan_limit")

    def test_tailor_reorders_without_inventing_and_ats_check(self):
        job = self._seed_job()
        base = self.client.post("/api/resumes", json={"title": "Base", "content": self._base_content()}).json()

        ats = self.client.get(f"/api/resumes/{base['id']}/ats-check", params={"job_id": job["id"]})
        self.assertEqual(ats.status_code, 200, ats.text)
        report = ats.json()
        self.assertIn("Python", report["keywords"]["matched"])
        self.assertIn("Kubernetes", report["keywords"]["missing"])
        self.assertTrue(len(report["checks"]) >= 6)

        tailored = self.client.post(f"/api/resumes/{base['id']}/tailor", json={"job_id": job["id"]})
        self.assertEqual(tailored.status_code, 201, tailored.text)
        t_data = tailored.json()
        self.assertIn("changes", t_data)
        self.assertTrue(len(t_data["changes"]) >= 1)

        # Must prioritize Python before Ruby without adding Kubernetes
        langs_group = next(g for g in t_data["content"]["skills"] if g["group"] == "Languages")
        self.assertEqual(langs_group["items"][0], "Python")
        all_items = {i for g in t_data["content"]["skills"] for i in g["items"]}
        self.assertNotIn("Kubernetes", all_items)

        # Must reorder FastAPI/PostgreSQL bullet first
        bullets = t_data["content"]["experience"][0]["bullets"]
        self.assertIn("FastAPI", bullets[0])

    def test_exports_and_multipage_pdf(self):
        big = self._base_content()
        big["experience"] = [
            {
                "company": f"Company {i}",
                "title": "Senior Engineer",
                "location": "Remote",
                "start": "2020-01",
                "end": "2021-01",
                "current": False,
                "bullets": [f"Delivered major platform milestone number {j} improving throughput by 25%." for j in range(6)],
            }
            for i in range(10)
        ]
        rid = self.client.post("/api/resumes", json={"title": "My Export Resume", "template": "bunker", "content": big}).json()["id"]

        for tpl in ("bunker", "classic", "compact"):
            self.client.put(f"/api/resumes/{rid}", json={"template": tpl})
            r_pdf = self.client.get(f"/api/resumes/{rid}/export", params={"format": "pdf"})
            self.assertEqual(r_pdf.status_code, 200)
            self.assertTrue(r_pdf.content.startswith(b"%PDF-1.4"))
            self.assertIn("attachment;", r_pdf.headers.get("content-disposition", ""))
            # Multi-page check for bunker
            if tpl == "bunker":
                self.assertGreater(r_pdf.content.count(b"/Type /Page "), 1)
            txt, _ = resume_parser.extract_text(r_pdf.content, "out.pdf")
            self.assertIn("Dev Operator", txt)

        r_docx = self.client.get(f"/api/resumes/{rid}/export", params={"format": "docx"})
        self.assertEqual(r_docx.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r_docx.content)) as zf:
            names = set(zf.namelist())
            for req in ("[Content_Types].xml", "_rels/.rels", "word/_rels/document.xml.rels", "word/styles.xml", "word/document.xml"):
                self.assertIn(req, names)

        self.assertIn(b"Dev Operator", self.client.get(f"/api/resumes/{rid}/export", params={"format": "txt"}).content)
        self.assertIn(b"# Dev Operator", self.client.get(f"/api/resumes/{rid}/export", params={"format": "md"}).content)
        self.assertEqual(self.client.get(f"/api/resumes/{rid}/export", params={"format": "json"}).json()["basics"]["name"], "Dev Operator")
        self.assertEqual(self.client.get(f"/api/resumes/{rid}/export", params={"format": "exe"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
