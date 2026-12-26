import io
import unittest
import zipfile
import zlib
from unittest.mock import patch

from app.services import resume_parser, resume_render


def _build_cmap_pdf() -> bytes:
    """Build a synthetic PDF using FlateDecode, TJ kerning, octal escapes, hex strings, and ToUnicode CMap."""
    cmap = (
        b"/CIDInit /ProcSet findresource begin\n"
        b"12 dict begin\n"
        b"begincmap\n"
        b"1 beginbfchar\n"
        b"<0001> <0041>\n"  # A
        b"endbfchar\n"
        b"1 beginbfrange\n"
        b"<0002> <0004> <0042>\n"  # B, C, D
        b"endbfrange\n"
        b"endcmap\n"
    )
    cmap_z = zlib.compress(cmap)
    stream = (
        b"BT\n"
        b"/F1 12 Tf 1 0 0 1 50 750 Tm (Alex \\(Dev\\) Morgan) Tj\n"
        b"0 -16 Td [(alex@example.com) -220 (Remote)] TJ\n"
        b"/F2 12 Tf 0 -16 Td <0001000200030004> Tj\n"
        b"/F1 10 Tf 0 -16 Td (Summary\\041) Tj\n"
        b"0 -16 Td (Python and FastAPI engineer.) '\n"
        b"ET\n"
    )
    stream_z = zlib.compress(stream)
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [5 0 R] /Count 1 >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Font /Subtype /Type0 /BaseFont /Custom /ToUnicode 7 0 R >>",
        b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents 6 0 R >>",
        f"<< /Length {len(stream_z)} /Filter /FlateDecode >>\nstream\n".encode() + stream_z + b"\nendstream",
        f"<< /Length {len(cmap_z)} /Filter /FlateDecode >>\nstream\n".encode() + cmap_z + b"\nendstream",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    for i, o in enumerate(objs, 1):
        buf += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    buf += b"%%EOF\n"
    return bytes(buf)


def _build_table_docx() -> bytes:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        '<w:p><w:r><w:t>Jordan Lee</w:t></w:r></w:p>'
        '<w:tbl><w:tr>'
        '<w:tc><w:p><w:r><w:t>jordan.lee@example.com</w:t></w:r></w:p></w:tc>'
        '<w:tc><w:p><w:r><w:t>Seattle, WA</w:t></w:r></w:p></w:tc>'
        '</w:tr></w:tbl>'
        '<w:p><w:r><w:t>SKILLS</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>Python, PostgreSQL, Docker</w:t></w:r></w:p>'
        '</w:body></w:document>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", xml)
    return buf.getvalue()


class ResumeParserTests(unittest.TestCase):
    def test_date_range_parsing(self):
        s, e, cur, _ = resume_parser.parse_date_range("Jan 2021 – Present")
        self.assertEqual((s, e, cur), ("2021-01-01", None, True))

        s2, e2, cur2, _ = resume_parser.parse_date_range("2019 - 2022")
        self.assertEqual((s2, e2, cur2), ("2019-01-01", "2022-01-01", False))

        self.assertEqual(resume_parser.parse_single_date("03/2020"), "2020-03-01")

    def test_pdf_cmap_flate_octal_tj_extraction(self):
        text, warnings = resume_parser.extract_text(_build_cmap_pdf(), "test.pdf", "application/pdf")
        self.assertIn("Alex (Dev) Morgan", text)
        self.assertIn("alex@example.com", text)
        self.assertIn("Remote", text)
        self.assertIn("ABCD", text)
        self.assertIn("Summary!", text)
        self.assertIn("Python and FastAPI engineer.", text)
        self.assertEqual(warnings, [])

    def test_docx_table_extraction(self):
        res = resume_parser.parse_resume(content=_build_table_docx(), filename="jordan.docx")
        self.assertIn("jordan.lee@example.com | Seattle, WA", res["text"])
        self.assertEqual(res["parsed"]["full_name"], "Jordan Lee")
        self.assertEqual(res["parsed"]["email"], "jordan.lee@example.com")
        self.assertEqual(res["parsed"]["location"], "Seattle, WA")
        cats = {s["name"]: s["category"] for s in res["parsed"]["skills"]}
        self.assertEqual(cats.get("Python"), "language")
        self.assertEqual(cats.get("PostgreSQL"), "database")
        self.assertEqual(cats.get("Docker"), "cloud")

    def test_rtf_extraction(self):
        rtf = br"{\rtf1\ansi{\fonttbl{\f0 Arial;}}Sam Patel\par sam@example.com\par Skills\par Python, React\par}"
        text, _ = resume_parser.extract_text(rtf, "sam.rtf", "application/rtf")
        self.assertIn("Sam Patel", text)
        self.assertIn("sam@example.com", text)
        self.assertIn("Python, React", text)

    def test_scanned_pdf_warning(self):
        empty_pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
        text, warnings = resume_parser.extract_text(empty_pdf, "scan.pdf", "application/pdf")
        self.assertEqual(text, "")
        self.assertTrue(len(warnings) >= 1)

    def test_pdf_and_docx_round_trip(self):
        content = {
            "basics": {
                "name": "Nadia Karim",
                "headline": "Staff Platform Engineer",
                "email": "nadia.karim@example.com",
                "phone": "+1 212 555 0188",
                "location": "New York, NY",
                "linkedin": "https://linkedin.com/in/nadiakarim",
                "github": "https://github.com/nadiakarim",
                "website": "https://nadiakarim.io",
            },
            "summary": "Platform engineer with 8 years of experience building cloud infrastructure.",
            "skills": [
                {"group": "Languages", "items": ["Python", "Go", "SQL"]},
                {"group": "Cloud & DevOps", "items": ["Kubernetes", "Terraform", "AWS"]},
            ],
            "experience": [
                {
                    "title": "Staff Platform Engineer",
                    "company": "Acme Cloud",
                    "location": "New York, NY",
                    "start": "2021-01",
                    "end": "",
                    "current": True,
                    "bullets": ["Scaled Kubernetes clusters across 3 AWS regions.", "Reduced CI/CD build times by 50%."],
                },
                {
                    "title": "Software Engineer",
                    "company": "DataCore",
                    "location": "Boston, MA",
                    "start": "2018-06",
                    "end": "2020-12",
                    "current": False,
                    "bullets": ["Built Go telemetry services handling 10k events/sec."],
                },
            ],
            "education": [
                {
                    "degree": "B.S.",
                    "field": "Computer Science",
                    "institution": "Cornell University",
                    "start": "2014",
                    "end": "2018",
                    "grade": "3.9",
                }
            ],
            "projects": [
                {
                    "name": "KubeWatch",
                    "url": "https://github.com/nadiakarim/kubewatch",
                    "description": "Cluster health watcher built in Go.",
                    "bullets": [],
                    "technologies": ["Go", "Kubernetes"],
                }
            ],
            "certifications": [{"name": "CKA", "issuer": "CNCF", "date": "2022"}],
            "sections_order": ["summary", "skills", "experience", "projects", "education", "certifications"],
            "hidden_sections": [],
        }

        for fmt, ext in (("pdf", "pdf"), ("docx", "docx")):
            data, ctype, _ = resume_render.render(content, "bunker", fmt)
            res = resume_parser.parse_resume(content=data, filename=f"nadia.{ext}", content_type=ctype)
            p = res["parsed"]
            self.assertEqual(p["full_name"], "Nadia Karim", f"failed on {fmt}")
            self.assertEqual(p["email"], "nadia.karim@example.com", f"failed on {fmt}")
            self.assertIn("nadiakarim", p["linkedin_url"], f"failed on {fmt}")
            self.assertIn("nadiakarim", p["github_url"], f"failed on {fmt}")
            self.assertGreaterEqual(len(p["experiences"]), 2, f"failed on {fmt}: {p['experiences']}")
            self.assertTrue(any(e["is_current"] for e in p["experiences"]), f"failed on {fmt}")
            self.assertGreaterEqual(len(p["educations"]), 1, f"failed on {fmt}")
            skill_names = {s["name"] for s in p["skills"]}
            self.assertTrue({"Python", "Kubernetes", "Terraform"}.issubset(skill_names), f"failed on {fmt}: {skill_names}")

    def test_optional_ai_conservative_merge(self):
        with patch("app.services.ai.available", return_value=True), patch(
            "app.services.ai.complete_json",
            return_value={
                "full_name": "Should Not Overwrite",
                "headline": "Backend Architect",
                "certifications": [{"name": "GCP PCA", "issuer": "Google", "issued_date": "2024-01-01"}],
            },
        ):
            res = resume_parser.parse_resume(text="Rina Sen\nrina@example.com\nPython, Docker")
            self.assertEqual(res["engine"], "ai")
            self.assertEqual(res["parsed"]["full_name"], "Rina Sen")
            self.assertEqual(res["parsed"]["headline"], "Backend Architect")
            self.assertEqual(len(res["parsed"]["certifications"]), 1)

    def test_chromium_style_layout_regression(self):
        # Purely synthetic fixture reproducing multi-line header, standalone bullets,
        # wrapped lines, skill category sub-labels, project meta, and running footers.
        text = "\n".join([
            "Alex Rivera",
            "Full-Stack Engineer | Next.js, TypeScript, ASP.NET Core (C#), PostgreSQL",
            "Springfield, Exampleland (Open to Remote)",
            "|",
            "alex.rivera@example.com",
            "|",
            "+44 7700-900123",
            "|",
            "alexrivera.dev",
            "|",
            "github.com/alexrivera",
            "linkedin.com/in/alexrivera",
            "PROFESSIONAL SUMMARY",
            "Full-stack engineer with 4+ years of experience building B2B SaaS products.",
            "EXPERIENCE",
            "Senior Software Developer",
            "2022 - Present",
            "Northwind Labs",
            "Bristol, Exampleland",
            "•",
            "Architected multi-tenant billing workflows using Next.js,",
            "TypeScript, ASP.NET Core, and PostgreSQL.",
            "•",
            "Built automated scheduled backups across Linux and Docker",
            "with structured audit logging.",
            "TECHNICAL SKILLS",
            "Languages:",
            "TypeScript, C#, SQL",
            "Backend & APIs:",
            "ASP.NET Core, .NET, Node.js, Billing &",
            "Subscription Systems",
            "Cloud, DevOps & Systems:",
            "Docker, Linux, CI/CD",
            "SELECTED PROJECTS",
            "CloudDock | Full-Stack (Frontend & Backend)",
            "clouddock.example.com",
            "Tech: Next.js, TypeScript, PostgreSQL",
            "•",
            "Engineered instance provisioning dashboards and renewal flows",
            "across customer and admin views.",
            "Alex Rivera - Full-Stack Engineer",
            "Page 1 of 2",
            "",
            "BackupKit | Desktop App",
            "backupkit.example.com",
            "Tech: Electron.js, Node.js, React",
            "•",
            "Implemented scheduled database dump orchestration with",
            "retention pruning.",
            "EDUCATION",
            "BBA in Management",
            "Currently Pursuing",
            "Riverside College, Springfield",
            "Springfield, Exampleland",
            "Alex Rivera - Full-Stack Engineer",
            "Page 2 of 2",
        ])
        p = resume_parser.parse_resume(text=text)["parsed"]
        self.assertEqual(p["full_name"], "Alex Rivera")
        self.assertEqual(p["email"], "alex.rivera@example.com")
        self.assertEqual(p["phone"], "+44 7700-900123")
        self.assertEqual(p["location"], "Springfield, Exampleland (Open to Remote)")
        self.assertEqual(p["website"], "https://alexrivera.dev")
        self.assertEqual(p["github_url"], "https://github.com/alexrivera")
        self.assertEqual(p["linkedin_url"], "https://linkedin.com/in/alexrivera")
        self.assertNotIn("asp.net", p["website"].lower())
        self.assertEqual(p["years_experience"], 4.0)

        self.assertEqual(len(p["experiences"]), 1)
        exp = p["experiences"][0]
        self.assertEqual(exp["company"], "Northwind Labs")
        self.assertEqual(exp["title"], "Senior Software Developer")
        self.assertTrue(exp["is_current"])
        self.assertEqual(len(exp["highlights"]), 2)
        self.assertIn("ASP.NET Core", exp["highlights"][0])
        self.assertIn("audit logging", exp["highlights"][1])
        self.assertEqual(exp["description"], "")

        skill_names = {s["name"] for s in p["skills"]}
        self.assertIn("ASP.NET Core", skill_names)
        self.assertIn(".NET", skill_names)
        self.assertIn("Billing & Subscription Systems", skill_names)
        self.assertIn("Docker", skill_names)
        self.assertFalse(any("DevOps & Systems:" in n for n in skill_names))
        self.assertEqual(p["languages"], [])

        self.assertEqual(len(p["projects"]), 2)
        self.assertEqual(p["projects"][0]["name"], "CloudDock")
        self.assertEqual(p["projects"][0]["role"], "Full-Stack (Frontend & Backend)")
        self.assertEqual(p["projects"][0]["url"], "https://clouddock.example.com")
        self.assertIn("admin views", p["projects"][0]["description"])
        self.assertEqual(p["projects"][1]["name"], "BackupKit")
        self.assertEqual(p["projects"][1]["url"], "https://backupkit.example.com")
        self.assertIn("retention pruning", p["projects"][1]["description"])

        self.assertEqual(len(p["educations"]), 1)
        edu = p["educations"][0]
        self.assertEqual(edu["degree"], "BBA")
        self.assertEqual(edu["field_of_study"], "Management")
        self.assertEqual(edu["institution"], "Riverside College, Springfield")
        self.assertEqual(edu["description"], "Currently Pursuing")


if __name__ == "__main__":
    unittest.main()
