"""Unit tests for normalization helpers, all source adapters, and submission channels."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from tests import base  # noqa: F401
from app.core import http
from app.integrations import normalize, registry
from app.integrations.sources import email_alerts

FIXTURES = Path(__file__).parent / "fixtures"


def _load_json(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _load_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class NormalizeTest(unittest.TestCase):
    def test_parse_salary_variants(self) -> None:
        self.assertEqual(normalize.parse_salary("$120k - $160k"), (120000, 160000, "USD"))
        self.assertEqual(normalize.parse_salary("120-160k USD"), (120000, 160000, "USD"))
        self.assertEqual(normalize.parse_salary("€65,000–€80,000 / year"), (65000, 80000, "EUR"))
        self.assertEqual(normalize.parse_salary("£50k+"), (50000, None, "GBP"))
        self.assertEqual(normalize.parse_salary("$75/hr"), (156000, 156000, "USD"))
        self.assertEqual(normalize.parse_salary("$5,000/month"), (60000, 60000, "USD"))
        self.assertEqual(normalize.parse_salary("Competitive salary"), (None, None, None))
        self.assertEqual(normalize.parse_salary(150000, 120000, "usd"), (120000, 150000, "USD"))

    def test_remote_type_employment_seniority_dates_fingerprint(self) -> None:
        self.assertEqual(normalize.detect_remote_type("Worldwide", "Engineer"), "remote")
        self.assertEqual(normalize.detect_remote_type("Berlin (Hybrid)", "Engineer"), "hybrid")
        self.assertEqual(normalize.detect_remote_type("London, UK", "Engineer", explicit_remote=False), "onsite")
        self.assertEqual(normalize.normalize_employment_type("Full-Time"), "full_time")
        self.assertEqual(normalize.normalize_employment_type("Part time"), "part_time")
        self.assertEqual(normalize.normalize_employment_type("Contractor / B2B"), "contract")
        self.assertEqual(normalize.normalize_employment_type("Summer Internship"), "internship")
        self.assertEqual(normalize.extract_seniority("Staff Backend Engineer"), "staff")
        self.assertEqual(normalize.extract_seniority("Sr. Python Developer"), "senior")
        self.assertEqual(normalize.extract_seniority("Junior QA Analyst"), "entry")
        self.assertEqual(normalize.extract_seniority("Engineering Manager"), "manager")
        self.assertEqual(normalize.parse_date("2026-12-25T10:00:00+00:00"), "2026-12-25T10:00:00Z")
        self.assertEqual(normalize.parse_date("Fri, 25 Dec 2026 12:00:00 +0000"), "2026-12-25T12:00:00Z")
        self.assertEqual(normalize.parse_date(1766640000000), normalize.parse_date(1766640000))
        self.assertEqual(
            normalize.fingerprint("Acme Inc.", "Senior Engineer", "Anywhere"),
            normalize.fingerprint("Acme", "senior engineer", "Worldwide"),
        )


class AdaptersTest(unittest.TestCase):
    def test_registry_contains_all_sources_and_channels(self) -> None:
        expected = {
            "remoteok", "weworkremotely", "remotive", "arbeitnow", "himalayas", "jobicy",
            "greenhouse", "lever", "ashby", "smartrecruiters", "workable",
            "career_pages", "rss", "email_alerts", "linkedin", "indeed", "wellfound", "manual",
            "email_smtp", "webhook_submit",
        }
        self.assertTrue(expected.issubset(set(registry.SOURCES.keys())))
        self.assertEqual(len(registry.catalog(include_channels=False)), 18)
        self.assertEqual(len(registry.catalog(include_channels=True)), 20)

    def test_public_api_adapters(self) -> None:
        cases = [
            ("remoteok", "remoteok.json", {}, 2, "Senior Python Engineer"),
            ("remotive", "remotive.json", {"category": "software-dev"}, 1, "Senior Full Stack Developer"),
            ("arbeitnow", "arbeitnow.json", {}, 1, "Senior Backend Engineer"),
            ("himalayas", "himalayas.json", {}, 1, "Machine Learning Engineer"),
            ("jobicy", "jobicy.json", {"tag": "kubernetes"}, 1, "Platform Engineer"),
        ]
        for key, fixture, cfg, count, first_title in cases:
            with self.subTest(source=key):
                with patch.object(http, "get_json", return_value=_load_json(fixture)):
                    jobs = registry.get_source(key).fetch(cfg, {})
                self.assertEqual(len(jobs), count)
                self.assertEqual(jobs[0].title, first_title)
                if key == "remoteok":
                    self.assertNotIn("<script", jobs[0].description_html.lower())

    def test_rss_and_wwr_adapters(self) -> None:
        with patch.object(http, "get_text", return_value=_load_text("weworkremotely.xml")):
            wwr = registry.get_source("weworkremotely").fetch({}, {})
        self.assertEqual(len(wwr), 2)
        self.assertEqual(wwr[0].company, "Orbit Systems")
        self.assertEqual(wwr[0].title, "Staff Backend Engineer")
        self.assertEqual(wwr[0].remote_type, "remote")
        self.assertEqual(wwr[1].salary_min, 187200)

        with patch.object(http, "get_text", return_value=_load_text("atom_jobs.xml")):
            atom = registry.get_source("rss").fetch({"urls": ["https://cloudforge.example/jobs.atom"]}, {})
        self.assertEqual(len(atom), 1)
        self.assertEqual(atom[0].company, "CloudForge")
        self.assertEqual(atom[0].title, "Senior DevOps Engineer")

    def test_ats_adapters(self) -> None:
        with patch.object(http, "get_json", return_value=_load_json("greenhouse.json")):
            gh = registry.get_source("greenhouse").fetch({"boards": ["https://boards.greenhouse.io/acme"]}, {})
        self.assertEqual(len(gh), 1)
        self.assertEqual(gh[0].apply_method, "ats")
        self.assertEqual(gh[0].salary_min, 190000)
        self.assertNotIn("&lt;p&gt;", gh[0].description)

        with patch.object(http, "get_json", return_value=_load_json("lever.json")):
            lv = registry.get_source("lever").fetch({"companies": ["netlify"]}, {})
        self.assertEqual(len(lv), 1)
        self.assertEqual(lv[0].remote_type, "remote")
        self.assertEqual(lv[0].salary_max, 185000)

        with patch.object(http, "get_json", return_value=_load_json("ashby.json")):
            ab = registry.get_source("ashby").fetch({"boards": ["linear"]}, {})
        self.assertEqual(len(ab), 1)
        self.assertEqual(ab[0].salary_min, 180000)
        self.assertEqual(ab[0].salary_max, 220000)

        with patch.object(http, "get_json", return_value=_load_json("smartrecruiters.json")):
            sr = registry.get_source("smartrecruiters").fetch({"companies": ["Square"]}, {})
        self.assertEqual(len(sr), 1)
        self.assertIn("jobs.smartrecruiters.com/Square/sr-8899", sr[0].url)

        with patch.object(http, "post_json", return_value=_load_json("workable.json")):
            wk = registry.get_source("workable").fetch({"accounts": ["acme-labs"]}, {})
        self.assertEqual(len(wk), 1)
        self.assertEqual(wk[0].remote_type, "hybrid")

    def test_career_pages_json_ld_respects_robots(self) -> None:
        mock_get = MagicMock(return_value=_load_text("career_page.html"))
        with patch.object(http, "get_text", mock_get):
            jobs = registry.get_source("career_pages").fetch({"urls": ["https://meridian.example/careers"]}, {})
        mock_get.assert_called_once_with("https://meridian.example/careers", respect_robots=True)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].company, "Meridian Security")
        self.assertEqual(jobs[0].remote_type, "remote")
        self.assertEqual(jobs[0].url, "https://meridian.example/careers/mer-77")

    def test_email_alerts_parser_and_imap_fetch(self) -> None:
        eml = (FIXTURES / "alert_email.eml").read_bytes()
        parsed = email_alerts.parse_alert_email(eml)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0].title, "Senior Python Engineer")
        self.assertEqual(parsed[0].company, "Helios Tech")
        self.assertEqual(parsed[0].salary_min, 160000)
        self.assertEqual(parsed[0].source, "linkedin")
        self.assertNotIn("trk=", parsed[0].url)
        self.assertEqual(parsed[1].source, "indeed")
        self.assertIn("jk=deadbeef99", parsed[1].url)

        fake_imap = MagicMock()
        fake_imap.select.return_value = ("OK", [b"1"])
        fake_imap.search.return_value = ("OK", [b"1"])
        fake_imap.fetch.return_value = ("OK", [(b"1 (RFC822 {100})", eml)])
        with patch("app.integrations.sources.email_alerts.imaplib.IMAP4_SSL", return_value=fake_imap):
            jobs = registry.get_source("email_alerts").fetch(
                {"host": "imap.example.com", "username": "u@example.com"},
                {"imap_password": "secret"},
            )
        self.assertEqual(len(jobs), 2)
        fake_imap.login.assert_called_once_with("u@example.com", "secret")
        fake_imap.logout.assert_called_once()

    def test_assisted_and_manual_never_scrape(self) -> None:
        with patch.object(http, "request", side_effect=AssertionError("Must not call HTTP")):
            for key in ("linkedin", "indeed", "wellfound", "manual"):
                adapter = registry.get_source(key)
                self.assertFalse(adapter.supports_discovery)
                self.assertEqual(adapter.fetch({}, {}), [])
                res = adapter.test({}, {})
                self.assertTrue(res["ok"])

    def test_submission_channels_test(self) -> None:
        smtp_ch = registry.get_source("email_smtp")
        self.assertEqual(smtp_ch.kind, "channel")
        self.assertTrue(smtp_ch.supports_apply)
        self.assertFalse(smtp_ch.supports_discovery)
        fake_smtp = MagicMock()
        fake_smtp.__enter__.return_value = fake_smtp
        with patch("app.integrations.sources.channels.smtplib.SMTP", return_value=fake_smtp):
            res = smtp_ch.test({"host": "smtp.example.com", "port": 587, "username": "u", "from_addr": "u@example.com"}, {"password": "pw"})
        self.assertTrue(res["ok"])
        fake_smtp.login.assert_called_once_with("u", "pw")

        wh_ch = registry.get_source("webhook_submit")
        fake_resp = http.Response(status=200, headers={}, body=b'{"ok":true}', url="https://hooks.example/cb")
        with patch.object(http, "request", return_value=fake_resp) as mock_req:
            res = wh_ch.test({"url": "https://hooks.example/cb"}, {"signing_secret": "topsecret"})
        self.assertTrue(res["ok"])
        sent_headers = mock_req.call_args.kwargs["headers"]
        self.assertTrue(sent_headers["X-CareerBunker-Signature"].startswith("sha256="))


if __name__ == "__main__":
    unittest.main()
