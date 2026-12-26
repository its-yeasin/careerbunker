"""Outbound submission channels (user-owned SMTP mailbox and custom webhook)."""
from __future__ import annotations

import hashlib
import hmac
import json
import smtplib
import ssl
from typing import Any, Dict, List, Optional

from app.core import http
from app.integrations.base import NormalizedJob, SourceAdapter, clean_url


class EmailSmtpChannel(SourceAdapter):
    key = "email_smtp"
    name = "Email (SMTP)"
    kind = "channel"
    description = "Send job applications directly from your own email mailbox when a listing accepts email applications."
    website = ""
    compliance = "Sends only from your own authorized SMTP credentials when you approve (or explicitly enable auto-apply)."
    supports_discovery = False
    supports_apply = True
    requires_config = True
    default_enabled = False
    config_schema = [
        {"key": "host", "label": "SMTP host", "type": "text", "required": True, "placeholder": "smtp.gmail.com", "help": "Your email provider's outbound SMTP host.", "secret": False},
        {"key": "port", "label": "SMTP port", "type": "number", "required": False, "placeholder": "587", "help": "587 for STARTTLS or 465 for SSL.", "secret": False},
        {"key": "username", "label": "SMTP username", "type": "text", "required": False, "placeholder": "you@gmail.com", "help": "Username for SMTP authentication.", "secret": False},
        {"key": "password", "label": "SMTP password / app password", "type": "password", "required": False, "placeholder": "App-specific password", "help": "Stored Fernet-encrypted at rest.", "secret": True},
        {"key": "from_addr", "label": "From address", "type": "text", "required": True, "placeholder": "Your Name <you@gmail.com>", "help": "Sender address shown to recruiters.", "secret": False},
        {"key": "starttls", "label": "Use STARTTLS", "type": "bool", "required": False, "placeholder": "", "help": "Enable STARTTLS upgrade (typical for port 587).", "secret": False},
        {"key": "ssl", "label": "Use SSL/TLS", "type": "bool", "required": False, "placeholder": "", "help": "Direct SSL/TLS socket (typical for port 465).", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        return []

    def test(self, config: Dict[str, Any], secrets: Dict[str, Any]) -> Dict[str, Any]:
        cfg = config or {}
        sec = secrets or {}
        host = str(cfg.get("host") or "").strip()
        from_addr = str(cfg.get("from_addr") or "").strip()
        if not host or not from_addr:
            return {"ok": False, "message": "SMTP host and from_addr are required.", "sample": []}
        try:
            port = int(cfg.get("port") or (465 if cfg.get("ssl") else 587))
        except (TypeError, ValueError):
            port = 587
        try:
            if cfg.get("ssl"):
                server: smtplib.SMTP = smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=15)
            else:
                server = smtplib.SMTP(host, port, timeout=15)
                if cfg.get("starttls", True):
                    server.starttls(context=ssl.create_default_context())
            with server:
                if cfg.get("username"):
                    server.login(str(cfg["username"]), str(sec.get("password") or ""))
                server.noop()
            return {"ok": True, "message": f"SMTP connection to {host}:{port} succeeded.", "sample": []}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "message": f"SMTP connection failed: {exc}", "sample": []}


class WebhookSubmitChannel(SourceAdapter):
    key = "webhook_submit"
    name = "Webhook Submit"
    kind = "channel"
    description = "POST approved application packets (signed with HMAC-SHA256) to your own automation endpoint."
    website = ""
    compliance = "Delivers application packets solely to a URL you own and configure."
    supports_discovery = False
    supports_apply = True
    requires_config = True
    default_enabled = False
    config_schema = [
        {"key": "url", "label": "Webhook URL", "type": "text", "required": True, "placeholder": "https://hooks.yourdomain.com/careerbunker", "help": "HTTPS endpoint receiving POST application packet JSON.", "secret": False},
        {"key": "signing_secret", "label": "Signing secret", "type": "password", "required": False, "placeholder": "Optional HMAC secret", "help": "Used to compute X-CareerBunker-Signature (sha256=...).", "secret": True},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        return []

    def test(self, config: Dict[str, Any], secrets: Dict[str, Any]) -> Dict[str, Any]:
        url = clean_url((config or {}).get("url"))
        if not url:
            return {"ok": False, "message": "Enter a valid http:// or https:// webhook URL.", "sample": []}
        payload = {"event": "ping", "source": "careerbunker"}
        raw_body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json", "X-CareerBunker-Event": "ping"}
        secret = str((secrets or {}).get("signing_secret") or "")
        if secret:
            sig = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
            headers["X-CareerBunker-Signature"] = f"sha256={sig}"
        try:
            resp = http.request("POST", url, data=raw_body, headers=headers, timeout=15, retries=0)
            if 200 <= resp.status < 300:
                return {"ok": True, "message": f"Webhook responded with HTTP {resp.status}.", "sample": []}
            return {"ok": False, "message": f"Webhook returned HTTP {resp.status}.", "sample": []}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "message": f"Webhook request failed: {exc}", "sample": []}
