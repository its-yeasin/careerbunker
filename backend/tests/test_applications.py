import hashlib
import hmac
import json
import unittest
from unittest.mock import patch

from app.core import crypto, http
from app.db import now_iso, session_scope
from app.services import applications as app_svc, mailer, profile as profile_svc
from app.workers import queue
from tests.base import APITestCase, new_client, register_user


def _seed_job(
    *,
    source: str = "remoteok",
    title: str = "Senior Backend Engineer",
    company: str = "Acme Corp",
    url: str = "https://acme.example.com/jobs/1",
    apply_url: str = "https://acme.example.com/jobs/1/apply",
    apply_email: str | None = None,
    raw: dict | None = None,
) -> dict:
    import uuid

    with session_scope() as db:
        return db.insert(
            "jobs",
            {
                "source": source,
                "external_id": uuid.uuid4().hex,
                "fingerprint": uuid.uuid4().hex[:20],
                "url": url,
                "apply_url": apply_url,
                "apply_email": apply_email,
                "apply_method": "email" if apply_email else "external",
                "title": title,
                "company": company,
                "location": "Remote",
                "remote_type": "remote",
                "description": "Build distributed Python services.",
                "raw": raw or {},
            },
        )


def _seed_user_job(user_id: str, job_id: str, score: int = 92, status: str = "new") -> dict:
    with session_scope() as db:
        return db.insert(
            "user_jobs",
            {
                "user_id": user_id,
                "job_id": job_id,
                "status": status,
                "match_score": score,
                "discovered_via": "test",
            },
        )


def _verify_ready_candidate(user_id: str, *, with_resume: bool = True, with_verified_answers: bool = True) -> dict:
    """Seed verified profile submission fields, default resume, and verified eligibility answers."""
    out = {}
    with session_scope() as db:
        prof = profile_svc.get_profile_row(db, user_id)
        db.update(
            "candidate_profiles",
            prof["id"],
            {
                "full_name": "Ada Lovelace",
                "email": "ada@example.com",
                "phone": "+1-555-0100",
                "location": "London, UK",
                "work_authorization": [{"country": "UK", "status": "Citizen", "note": ""}],
                "requires_sponsorship": False,
                "verified_fields": {
                    "full_name": True,
                    "email": True,
                    "phone": True,
                    "location": True,
                    "work_authorization": True,
                    "requires_sponsorship": True,
                },
            },
            user_id=user_id,
        )
        if with_resume:
            out["resume"] = db.insert(
                "resumes",
                {
                    "user_id": user_id,
                    "title": "Main ATS Resume",
                    "is_default": True,
                    "content": {
                        "basics": {"name": "Ada Lovelace", "email": "ada@example.com"},
                        "summary": "Experienced systems engineer.",
                        "experience": [{"company": "Engine Lab", "title": "Engineer", "start": "2022", "end": "2026", "bullets": ["Built APIs."]}],
                    },
                },
            )
        if with_verified_answers:
            for row in db.find("answer_entries", {"user_id": user_id}):
                if row.get("question_key") == "work_authorization":
                    db.update("answer_entries", row["id"], {"answer": "Yes, authorized.", "verified": True}, user_id=user_id)
                elif row.get("question_key") == "visa_sponsorship":
                    db.update("answer_entries", row["id"], {"answer": "No", "verified": True}, user_id=user_id)
    return out


class ApplicationsTests(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.uid = self.user["id"]

    def test_verification_gate_blocks_unverified_then_passes_after_recheck(self):
        job = _seed_job()
        uj = _seed_user_job(self.uid, job["id"], score=85)

        r = self.client.post("/api/applications", json={"user_job_id": uj["id"]})
        self.assertEqual(r.status_code, 201, r.text)
        app = r.json()
        self.assertEqual(app["status"], "needs_manual_action")
        codes = {i["code"] for i in app["verification_issues"]}
        self.assertIn("unverified_profile_field", codes)
        self.assertIn("missing_resume", codes)
        self.assertIn("missing_answer", codes)

        # Approving must fail with 409 verification_required
        blocked = self.client.post(f"/api/applications/{app['id']}/approve")
        self.assertEqual(blocked.status_code, 409, blocked.text)
        self.assertEqual(blocked.json()["error"]["code"], "verification_required")
        self.assertTrue(blocked.json()["error"]["details"]["issues"])

        # Seed verified profile + resume + answers and recheck
        seeded = _verify_ready_candidate(self.uid)
        with session_scope() as db:
            db.update("applications", app["id"], {"resume_id": seeded["resume"]["id"]}, user_id=self.uid)
            # Attach draft cover letter and confirm review gate blocks it
            cl = db.insert(
                "cover_letters",
                {"user_id": self.uid, "job_id": job["id"], "title": "Draft CL", "body": "Hello", "status": "draft"},
            )
            db.update("applications", app["id"], {"cover_letter_id": cl["id"]}, user_id=self.uid)

        rechecked = self.client.post(f"/api/applications/{app['id']}/recheck")
        self.assertEqual(rechecked.status_code, 200, rechecked.text)
        self.assertEqual([i["code"] for i in rechecked.json()["verification_issues"]], ["unapproved_cover_letter"])

        # Approve cover letter -> recheck clears issues -> pending_approval
        with session_scope() as db:
            db.update("cover_letters", cl["id"], {"status": "approved"}, user_id=self.uid)
        rechecked2 = self.client.post(f"/api/applications/{app['id']}/recheck")
        self.assertEqual(rechecked2.status_code, 200)
        self.assertEqual(rechecked2.json()["verification_issues"], [])
        self.assertEqual(rechecked2.json()["status"], "pending_approval")

    def test_handoff_approval_and_mark_submitted_flow(self):
        _verify_ready_candidate(self.uid)
        job = _seed_job(source="linkedin", apply_url="https://www.linkedin.com/jobs/view/123")
        uj = _seed_user_job(self.uid, job["id"], score=90)

        r = self.client.post("/api/applications", json={"user_job_id": uj["id"]})
        self.assertEqual(r.status_code, 201, r.text)
        app = r.json()
        self.assertEqual(app["submission_method"], "handoff")
        # Auto-generated cover letter starts as draft and requires review by default
        self.assertIsNotNone(app["cover_letter_id"])
        self.assertEqual([i["code"] for i in app["verification_issues"]], ["unapproved_cover_letter"])
        self.assertEqual(app["status"], "needs_manual_action")

        with session_scope() as db:
            db.update("cover_letters", app["cover_letter_id"], {"status": "approved"}, user_id=self.uid)
        rechecked = self.client.post(f"/api/applications/{app['id']}/recheck")
        self.assertEqual(rechecked.status_code, 200, rechecked.text)
        app = rechecked.json()
        self.assertEqual(app["status"], "pending_approval")

        # Packet contains verified fields and instructions
        pkt = self.client.get(f"/api/applications/{app['id']}/packet")
        self.assertEqual(pkt.status_code, 200, pkt.text)
        self.assertEqual(pkt.json()["profile_fields"]["full_name"], "Ada Lovelace")
        self.assertTrue(pkt.json()["instructions"])

        # Approve -> worker transitions handoff to needs_manual_action
        approved = self.client.post(f"/api/applications/{app['id']}/approve")
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["status"], "approved")
        queue.run_pending()

        after = self.client.get(f"/api/applications/{app['id']}").json()
        self.assertEqual(after["status"], "needs_manual_action")

        # Manual mark-submitted completes flow
        sub = self.client.post(f"/api/applications/{app['id']}/mark-submitted", json={"external_ref": "li-123"})
        self.assertEqual(sub.status_code, 200, sub.text)
        self.assertEqual(sub.json()["status"], "submitted")
        self.assertEqual(sub.json()["external_ref"], "li-123")

        # Check queue and pipeline endpoints
        q_resp = self.client.get("/api/applications/queue")
        self.assertEqual(q_resp.status_code, 200)
        p_resp = self.client.get("/api/applications/pipeline")
        self.assertEqual(p_resp.status_code, 200)
        submitted_col = next(c for c in p_resp.json()["columns"] if c["status"] == "submitted")
        self.assertTrue(any(i["id"] == app["id"] for i in submitted_col["items"]))

    def test_email_auto_apply_into_outbox(self):
        _verify_ready_candidate(self.uid)
        with session_scope() as db:
            db.insert(
                "platform_connections",
                {
                    "user_id": self.uid,
                    "source_key": "email_smtp",
                    "enabled": True,
                    "status": "connected",
                    "config": {
                        "host": "smtp.example.com",
                        "port": 587,
                        "username": "ada@example.com",
                        "from_addr": "ada@example.com",
                        "starttls": True,
                        "ssl": False,
                    },
                    "secrets_encrypted": crypto.encrypt_json({"password": "app-password"}),
                },
            )
            prefs = db.find_one("automation_settings", {"user_id": self.uid})
            db.update(
                "automation_settings",
                prefs["id"],
                {
                    "apply_mode": "auto",
                    "auto_queue_min_score": 75,
                    "auto_apply_min_score": 88,
                    "daily_application_cap": 5,
                    "require_cover_letter_review": False,
                },
                user_id=self.uid,
            )

        job = _seed_job(source="remoteok", apply_email="hiring@acme.example.com", title="Staff Engineer")
        _seed_user_job(self.uid, job["id"], score=95, status="new")
        # Low-score job stays in pending_approval
        low_job = _seed_job(source="remoteok", apply_email="jobs@low.example.com", title="Junior Role")
        _seed_user_job(self.uid, low_job["id"], score=80, status="new")

        before_outbox = len(mailer.OUTBOX)
        with session_scope() as db:
            queue.enqueue(db, "apply.auto_queue", {"user_id": self.uid, "trigger": "manual"}, user_id=self.uid)
        queue.run_pending()

        self.assertEqual(len(mailer.OUTBOX), before_outbox + 1)
        msg = mailer.OUTBOX[-1]
        self.assertEqual(msg["To"], "hiring@acme.example.com")
        self.assertIn("Staff Engineer", msg["Subject"])
        atts = list(msg.iter_attachments())
        self.assertEqual(len(atts), 2)
        pdf_att = next(a for a in atts if a.get_filename().endswith(".pdf"))
        self.assertTrue(pdf_att.get_payload(decode=True).startswith(b"%PDF-"))

        apps = self.client.get("/api/applications").json()["items"]
        by_title = {a["role_title"]: a for a in apps}
        self.assertEqual(by_title["Staff Engineer"]["status"], "submitted")
        self.assertEqual(by_title["Junior Role"]["status"], "pending_approval")

    def test_webhook_auto_apply_hmac_signature(self):
        _verify_ready_candidate(self.uid)
        secret = "whsec_test_secret_123"
        with session_scope() as db:
            db.insert(
                "platform_connections",
                {
                    "user_id": self.uid,
                    "source_key": "webhook_submit",
                    "enabled": True,
                    "status": "connected",
                    "config": {"url": "https://hooks.example.com/apply"},
                    "secrets_encrypted": crypto.encrypt_json({"signing_secret": secret}),
                },
            )
            prefs = db.find_one("automation_settings", {"user_id": self.uid})
            db.update(
                "automation_settings",
                prefs["id"],
                {
                    "apply_mode": "approval",
                    "auto_apply_min_score": 80,
                    "auto_generate_cover_letters": False,
                },
                user_id=self.uid,
            )

        job = _seed_job(source="remoteok", title="Platform Engineer")
        uj = _seed_user_job(self.uid, job["id"], score=91)
        app = self.client.post("/api/applications", json={"user_job_id": uj["id"]}).json()
        self.assertEqual(app["submission_method"], "webhook")

        captured = {}

        def fake_request(method, url, **kwargs):
            captured["method"] = method
            captured["url"] = url
            captured["headers"] = kwargs.get("headers") or {}
            captured["data"] = kwargs.get("data") or b""
            return http.Response(status=200, headers={"content-type": "application/json"}, body=b'{"id":"wh-99"}', url=url)

        with patch("app.core.http.request", side_effect=fake_request):
            resp = self.client.post(f"/api/applications/{app['id']}/approve")
            self.assertEqual(resp.status_code, 200, resp.text)
            queue.run_pending()

        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["url"], "https://hooks.example.com/apply")
        expected_sig = "sha256=" + hmac.new(secret.encode(), captured["data"], hashlib.sha256).hexdigest()
        self.assertEqual(captured["headers"]["X-CareerBunker-Signature"], expected_sig)
        parsed = json.loads(captured["data"].decode("utf-8"))
        self.assertEqual(parsed["application_id"], app["id"])
        self.assertEqual(parsed["packet"]["profile_fields"]["full_name"], "Ada Lovelace")

        final_app = self.client.get(f"/api/applications/{app['id']}").json()
        self.assertEqual(final_app["status"], "submitted")
        self.assertEqual(final_app["external_ref"], "wh-99")

    def test_manual_external_log_and_cross_tenant_isolation(self):
        r = self.client.post(
            "/api/applications",
            json={"company": "Globex", "role_title": "SRE", "job_url": "https://globex.test/sre", "status": "submitted"},
        )
        self.assertEqual(r.status_code, 201, r.text)
        app_id = r.json()["id"]
        self.assertEqual(r.json()["status"], "submitted")

        ev = self.client.post(f"/api/applications/{app_id}/events", json={"message": "Spoke with recruiter"})
        self.assertEqual(ev.status_code, 201, ev.text)

        other = new_client()
        register_user(other)
        self.assertEqual(other.get(f"/api/applications/{app_id}").status_code, 404)
        self.assertEqual(other.patch(f"/api/applications/{app_id}", json={"notes": "hack"}).status_code, 404)
        self.assertEqual(other.delete(f"/api/applications/{app_id}").status_code, 404)
        self.assertEqual(other.get(f"/api/applications/{app_id}/packet").status_code, 404)


    def test_daily_cap_and_global_auto_disable_block_auto(self):
        _verify_ready_candidate(self.uid)
        with session_scope() as db:
            db.insert(
                "platform_connections",
                {
                    "user_id": self.uid,
                    "source_key": "webhook_submit",
                    "enabled": True,
                    "status": "connected",
                    "config": {"url": "https://hooks.example.com/apply"},
                    "secrets_encrypted": crypto.encrypt_json({}),
                },
            )
            prefs = db.find_one("automation_settings", {"user_id": self.uid})
            db.update("automation_settings", prefs["id"], {"daily_application_cap": 1, "auto_apply_min_score": 80}, user_id=self.uid)
            db.insert(
                "applications",
                {
                    "user_id": self.uid,
                    "company": "Already Applied",
                    "role_title": "Engineer",
                    "status": "submitted",
                    "submitted_at": now_iso(),
                },
            )

        job = _seed_job(source="remoteok")
        uj = _seed_user_job(self.uid, job["id"], score=95)
        app = self.client.post("/api/applications", json={"user_job_id": uj["id"]}).json()
        codes = {i["code"] for i in app["verification_issues"]}
        self.assertIn("daily_cap", codes)

        with session_scope() as db:
            from app.services import system

            old_global = system.get_global_settings(db)
            system.set_global_settings(db, {"global_auto_apply_enabled": False})
            try:
                auto_issues = app_svc.verification_issues(db, self.user, db.get("applications", app["id"]), for_auto=True)
                self.assertIn("unsupported_auto", {i["code"] for i in auto_issues})
            finally:
                system.set_global_settings(db, {"global_auto_apply_enabled": old_global["global_auto_apply_enabled"]})

    def test_tos_blocks_assisted_source_auto(self):
        _verify_ready_candidate(self.uid)
        with session_scope() as db:
            db.insert(
                "platform_connections",
                {
                    "user_id": self.uid,
                    "source_key": "webhook_submit",
                    "enabled": True,
                    "status": "connected",
                    "config": {"url": "https://hooks.example.com/apply"},
                },
            )
        from app.services import submitters

        for src in ("linkedin", "indeed", "wellfound"):
            job = _seed_job(source=src, apply_email="hr@example.com")
            with session_scope() as db:
                self.assertEqual(submitters.pick_method(db, self.uid, job), "handoff")
                self.assertFalse(submitters.can_auto(db, self.uid, job))


if __name__ == "__main__":
    unittest.main()
