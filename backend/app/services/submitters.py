"""Application submission adapters: handoff (universal), email (user SMTP), webhook (HMAC-SHA256).

CareerBunker strictly respects platform Terms of Service:
* Assisted sources (LinkedIn, Indeed, Wellfound) are NEVER auto-submitted.
* Universal submission method is ``handoff`` (user reviews the prepared packet
  and submits directly on the employer's site, then marks submitted).
* Automated submission is supported ONLY via the user's own ``email_smtp``
  connection (when ``job.apply_email`` is present) or the user's own
  ``webhook_submit`` endpoint (signed with ``X-CareerBunker-Signature``).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from app.core import crypto, http
from app.db import Session, now_iso
from app.services import mailer

ASSISTED_SOURCES = frozenset({"linkedin", "indeed", "wellfound"})
SUPPORTED_METHODS = ("handoff", "email", "webhook")


def _safe_filename(text: str, ext: str, fallback: str = "resume") -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", (text or "").strip()).strip("._-")
    clean = (clean or fallback)[:80]
    ext = (ext or "pdf").lstrip(".")
    return f"{clean}.{ext}"


def _is_assisted_source(job: Optional[Dict[str, Any]]) -> bool:
    if not job:
        return False
    return (job.get("source") or "").strip().lower() in ASSISTED_SOURCES


def _valid_http_url(url: Any) -> bool:
    if not isinstance(url, str) or not url.strip():
        return False
    parsed = urllib.parse.urlparse(url.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def get_connection(db: Session, user_id: str, source_key: str) -> Optional[Dict[str, Any]]:
    """Return enabled connection dict with decrypted ``secrets``, or None."""
    row = db.find_one("platform_connections", {"user_id": user_id, "source_key": source_key})
    if not row or not row.get("enabled"):
        return None
    config = row.get("config") if isinstance(row.get("config"), dict) else {}
    secrets = crypto.decrypt_json(row.get("secrets_encrypted"))
    return {"row": row, "config": config, "secrets": secrets}


def _compose_email_text(user: Dict[str, Any], job: Dict[str, Any], packet: Dict[str, Any]) -> str:
    cl = packet.get("cover_letter") or {}
    cl_body = (cl.get("body") or "").strip()
    pf = packet.get("profile_fields") or {}
    name = pf.get("full_name") or pf.get("name") or user.get("full_name") or ""
    role = job.get("title") or "the open position"
    company = job.get("company") or ""

    parts: List[str] = []
    if cl_body:
        parts.append(cl_body)
    else:
        greeting = f"Dear {company} Hiring Team," if company else "Dear Hiring Team,"
        parts.append(f"{greeting}\n\nPlease find my application for the {role} position attached.")
        if pf.get("headline"):
            parts.append(str(pf["headline"]))

    contact_lines: List[str] = []
    if name:
        contact_lines.append(name)
    if pf.get("email"):
        contact_lines.append(str(pf["email"]))
    if pf.get("phone"):
        contact_lines.append(str(pf["phone"]))
    if pf.get("location"):
        contact_lines.append(str(pf["location"]))
    for key, label in (("linkedin_url", "LinkedIn"), ("github_url", "GitHub"), ("portfolio_url", "Portfolio"), ("website", "Website")):
        if pf.get(key):
            contact_lines.append(f"{label}: {pf[key]}")

    answers = [a for a in (packet.get("answers") or []) if a.get("verified") and (a.get("answer") or "").strip()]
    if answers:
        ans_lines = ["Application details:"]
        for a in answers:
            ans_lines.append(f"- {a.get('question', '').strip()}: {str(a.get('answer', '')).strip()}")
        parts.append("\n".join(ans_lines))

    if contact_lines:
        parts.append("--\n" + "\n".join(contact_lines))
    return "\n\n".join(parts)


def _esc_html(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class BaseSubmitter:
    key: str = "base"

    def can_auto(self, db: Session, user_id: str, job: Optional[Dict[str, Any]], app_row: Optional[Dict[str, Any]] = None) -> bool:
        return False

    def submit(
        self,
        db: Session,
        user: Dict[str, Any],
        app_row: Dict[str, Any],
        job: Optional[Dict[str, Any]],
        packet: Dict[str, Any],
        resume_bytes: Optional[bytes] = None,
        resume_ext: str = "pdf",
        resume_ctype: str = "application/pdf",
    ) -> Dict[str, Any]:
        raise NotImplementedError


class HandoffSubmitter(BaseSubmitter):
    key = "handoff"

    def can_auto(self, db: Session, user_id: str, job: Optional[Dict[str, Any]], app_row: Optional[Dict[str, Any]] = None) -> bool:
        return False

    def submit(
        self,
        db: Session,
        user: Dict[str, Any],
        app_row: Dict[str, Any],
        job: Optional[Dict[str, Any]],
        packet: Dict[str, Any],
        resume_bytes: Optional[bytes] = None,
        resume_ext: str = "pdf",
        resume_ctype: str = "application/pdf",
    ) -> Dict[str, Any]:
        return {
            "ok": True,
            "status": "needs_manual_action",
            "method": self.key,
            "external_ref": None,
            "message": "Application packet prepared for manual submission.",
            "error": None,
        }


class EmailSubmitter(BaseSubmitter):
    key = "email"

    def can_auto(self, db: Session, user_id: str, job: Optional[Dict[str, Any]], app_row: Optional[Dict[str, Any]] = None) -> bool:
        if not job or _is_assisted_source(job):
            return False
        apply_email = (job.get("apply_email") or "").strip()
        if not apply_email or "@" not in apply_email:
            return False
        conn = get_connection(db, user_id, "email_smtp")
        if not conn:
            return False
        return bool((conn["config"].get("host") or "").strip())

    def submit(
        self,
        db: Session,
        user: Dict[str, Any],
        app_row: Dict[str, Any],
        job: Optional[Dict[str, Any]],
        packet: Dict[str, Any],
        resume_bytes: Optional[bytes] = None,
        resume_ext: str = "pdf",
        resume_ctype: str = "application/pdf",
    ) -> Dict[str, Any]:
        if not self.can_auto(db, user["id"], job, app_row):
            return {
                "ok": False,
                "status": "failed",
                "method": self.key,
                "external_ref": None,
                "message": "Email submission is not available for this job or SMTP is not configured.",
                "error": "Email submission unavailable",
            }
        assert job is not None
        conn = get_connection(db, user["id"], "email_smtp")
        assert conn is not None
        cfg = conn["config"]
        sec = conn["secrets"]
        use_ssl = bool(cfg.get("ssl", False))
        smtp_override = {
            "host": (cfg.get("host") or "").strip(),
            "port": int(cfg.get("port") or (465 if use_ssl else 587)),
            "username": cfg.get("username") or "",
            "password": sec.get("password") or cfg.get("password") or "",
            "starttls": bool(cfg.get("starttls", not use_ssl)),
            "ssl": use_ssl,
        }
        pf = packet.get("profile_fields") or {}
        candidate_name = (pf.get("full_name") or pf.get("name") or user.get("full_name") or "").strip()
        raw_from = (cfg.get("from_addr") or cfg.get("username") or pf.get("email") or user.get("email") or "").strip()
        from_addr = mailer.format_from(candidate_name, raw_from) if candidate_name and "<" not in raw_from and "@" in raw_from else raw_from
        reply_to = (pf.get("email") or user.get("email") or "").strip() or None
        to_addr = (job.get("apply_email") or "").strip()
        role = (job.get("title") or app_row.get("role_title") or "Role").strip()
        subject = f"Application: {role} — {candidate_name}" if candidate_name else f"Application: {role}"

        text_body = _compose_email_text(user, job, packet)
        html_body = "".join(f"<p style='line-height:1.55;margin:0 0 12px'>{_esc_html(p).replace(chr(10), '<br>')}</p>" for p in text_body.split("\n\n") if p.strip())

        attachments: List[Tuple[str, bytes, str]] = []
        if resume_bytes:
            resume_filename = _safe_filename(f"{candidate_name or 'resume'}_{role}", resume_ext)
            attachments.append((resume_filename, resume_bytes, resume_ctype or "application/pdf"))
        cl_body = ((packet.get("cover_letter") or {}).get("body") or "").strip()
        if cl_body:
            cl_filename = _safe_filename(f"{candidate_name or 'candidate'}_cover_letter", "txt", fallback="cover_letter")
            attachments.append((cl_filename, cl_body.encode("utf-8"), "text/plain"))

        try:
            sent = mailer.send_email(
                to_addr,
                subject,
                text_body,
                html_body,
                reply_to=reply_to,
                attachments=attachments,
                smtp_override=smtp_override,
                from_addr=from_addr or None,
            )
        except Exception as exc:  # noqa: BLE001
            return {
                "ok": False,
                "status": "failed",
                "method": self.key,
                "external_ref": None,
                "message": "SMTP email submission failed.",
                "error": str(exc)[:500],
            }
        if not sent:
            return {
                "ok": False,
                "status": "failed",
                "method": self.key,
                "external_ref": None,
                "message": "Email could not be delivered via the configured SMTP server.",
                "error": "SMTP delivery returned False",
            }
        return {
            "ok": True,
            "status": "submitted",
            "method": self.key,
            "external_ref": f"email:{to_addr}",
            "message": f"Application emailed to {to_addr}.",
            "error": None,
        }


class WebhookSubmitter(BaseSubmitter):
    key = "webhook"

    def can_auto(self, db: Session, user_id: str, job: Optional[Dict[str, Any]], app_row: Optional[Dict[str, Any]] = None) -> bool:
        if job and _is_assisted_source(job):
            return False
        conn = get_connection(db, user_id, "webhook_submit")
        if not conn:
            return False
        return _valid_http_url(conn["config"].get("url"))

    def submit(
        self,
        db: Session,
        user: Dict[str, Any],
        app_row: Dict[str, Any],
        job: Optional[Dict[str, Any]],
        packet: Dict[str, Any],
        resume_bytes: Optional[bytes] = None,
        resume_ext: str = "pdf",
        resume_ctype: str = "application/pdf",
    ) -> Dict[str, Any]:
        if not self.can_auto(db, user["id"], job, app_row):
            return {
                "ok": False,
                "status": "failed",
                "method": self.key,
                "external_ref": None,
                "message": "Webhook submission is not configured or not permitted for this source.",
                "error": "Webhook submission unavailable",
            }
        conn = get_connection(db, user["id"], "webhook_submit")
        assert conn is not None
        url = str(conn["config"]["url"]).strip()
        secret = str(conn["secrets"].get("signing_secret") or "").strip()

        payload: Dict[str, Any] = {
            "event": "application.submit",
            "application_id": app_row["id"],
            "submitted_at": now_iso(),
            "user": {
                "id": user["id"],
                "email": user.get("email"),
                "full_name": user.get("full_name") or "",
            },
            "packet": packet,
        }
        if resume_bytes:
            candidate_name = ((packet.get("profile_fields") or {}).get("full_name") or user.get("full_name") or "resume").strip()
            role = (job.get("title") if job else app_row.get("role_title")) or "application"
            payload["resume_file"] = {
                "filename": _safe_filename(f"{candidate_name}_{role}", resume_ext),
                "content_type": resume_ctype or "application/pdf",
                "base64": base64.b64encode(resume_bytes).decode("ascii"),
            }

        raw_body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "X-CareerBunker-Event": "application.submit",
        }
        if secret:
            digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
            headers["X-CareerBunker-Signature"] = f"sha256={digest}"

        try:
            resp = http.request("POST", url, data=raw_body, headers=headers, retries=1, timeout=20)
        except http.HttpError as exc:
            return {
                "ok": False,
                "status": "failed",
                "method": self.key,
                "external_ref": None,
                "message": "Webhook endpoint rejected the submission.",
                "error": str(exc)[:500],
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "ok": False,
                "status": "failed",
                "method": self.key,
                "external_ref": None,
                "message": "Webhook submission failed.",
                "error": str(exc)[:500],
            }

        if resp.status >= 400:
            return {
                "ok": False,
                "status": "failed",
                "method": self.key,
                "external_ref": None,
                "message": f"Webhook endpoint returned HTTP {resp.status}.",
                "error": (resp.text or f"HTTP {resp.status}")[:500],
            }

        external_ref: Optional[str] = None
        try:
            data = resp.json()
            if isinstance(data, dict):
                for key in ("external_ref", "reference", "id"):
                    if data.get(key):
                        external_ref = str(data[key])[:200]
                        break
        except Exception:
            pass
        if not external_ref:
            external_ref = f"webhook:{resp.status}"

        return {
            "ok": True,
            "status": "submitted",
            "method": self.key,
            "external_ref": external_ref,
            "message": "Application delivered to configured webhook endpoint.",
            "error": None,
        }


HANDOFF = HandoffSubmitter()
EMAIL = EmailSubmitter()
WEBHOOK = WebhookSubmitter()

SUBMITTERS: Dict[str, BaseSubmitter] = {
    "handoff": HANDOFF,
    "email": EMAIL,
    "webhook": WEBHOOK,
}


def get_submitter(method: Optional[str]) -> BaseSubmitter:
    return SUBMITTERS.get((method or "handoff").strip().lower(), HANDOFF)


def pick_method(db: Session, user_id: str, job: Optional[Dict[str, Any]]) -> str:
    """Choose the best available submission method for a job."""
    if _is_assisted_source(job):
        return "handoff"
    if EMAIL.can_auto(db, user_id, job):
        return "email"
    if WEBHOOK.can_auto(db, user_id, job):
        return "webhook"
    return "handoff"


def can_auto(db: Session, user_id: str, job: Optional[Dict[str, Any]], app_row: Optional[Dict[str, Any]] = None) -> bool:
    method = (app_row.get("submission_method") if app_row else None) or pick_method(db, user_id, job)
    return get_submitter(method).can_auto(db, user_id, job, app_row)
