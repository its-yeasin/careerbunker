"""Outbound email via SMTP (stdlib). Falls back to logging when SMTP is not configured."""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr
from typing import Iterable, Optional, Tuple

from app.core.config import settings

log = logging.getLogger(__name__)

Attachment = Tuple[str, bytes, str]  # (filename, content, mime type)

# In test mode, sent messages are captured here instead of delivered.
OUTBOX: list = []


def send_email(
    to: str,
    subject: str,
    text: str,
    html: Optional[str] = None,
    *,
    reply_to: Optional[str] = None,
    attachments: Iterable[Attachment] = (),
    smtp_override: Optional[dict] = None,
    from_addr: Optional[str] = None,
) -> bool:
    """Send an email. ``smtp_override`` lets a user send via their own mailbox (apply-by-email)."""
    cfg = smtp_override or {
        "host": settings.smtp_host,
        "port": settings.smtp_port,
        "username": settings.smtp_username,
        "password": settings.smtp_password,
        "starttls": settings.smtp_starttls,
        "ssl": settings.smtp_ssl,
    }
    msg = EmailMessage()
    msg["From"] = from_addr or settings.mail_from
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=(parseaddr(msg["From"])[1].split("@")[-1] or "careerbunker.local"))
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    for filename, content, mime in attachments:
        maintype, _, subtype = mime.partition("/")
        msg.add_attachment(content, maintype=maintype or "application", subtype=subtype or "octet-stream", filename=filename)

    if settings.is_test:
        OUTBOX.append(msg)
        return True
    if not cfg.get("host"):
        log.info("SMTP not configured — email to %s not sent. Subject: %s", to, subject)
        return False
    try:
        if cfg.get("ssl"):
            server: smtplib.SMTP = smtplib.SMTP_SSL(cfg["host"], int(cfg.get("port") or 465), context=ssl.create_default_context(), timeout=30)
        else:
            server = smtplib.SMTP(cfg["host"], int(cfg.get("port") or 587), timeout=30)
            if cfg.get("starttls", True):
                server.starttls(context=ssl.create_default_context())
        with server:
            if cfg.get("username"):
                server.login(cfg["username"], cfg.get("password") or "")
            server.send_message(msg)
        return True
    except Exception as exc:  # pragma: no cover - network
        log.warning("Email to %s failed: %s", to, exc)
        if smtp_override:
            raise
        return False


def branded_html(title: str, body_html: str, cta_label: Optional[str] = None, cta_url: Optional[str] = None) -> str:
    cta = (
        f'<p style="margin:28px 0"><a href="{cta_url}" style="background:#E8590C;color:#fff;padding:12px 20px;'
        f'border-radius:6px;text-decoration:none;font-weight:600">{cta_label}</a></p>'
        if cta_label and cta_url
        else ""
    )
    return f"""<!doctype html><html><body style="margin:0;background:#F4F1EA;font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#1C1B18">
<table width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:32px 12px">
<table width="560" cellpadding="0" cellspacing="0" style="background:#fff;border:1px solid #E2DDD2;border-radius:10px">
<tr><td style="padding:22px 28px;border-bottom:3px solid #E8590C;background:#16150F;color:#F4F1EA;border-radius:10px 10px 0 0">
<strong style="letter-spacing:.14em;font-size:13px">CAREERBUNKER</strong><span style="color:#9C9684;font-size:12px"> · Your Career Command Center.</span></td></tr>
<tr><td style="padding:28px"><h1 style="font-size:20px;margin:0 0 14px">{title}</h1>{body_html}{cta}</td></tr>
<tr><td style="padding:16px 28px;color:#8A8474;font-size:12px;border-top:1px solid #EEE9DE">You are receiving this because of your CareerBunker notification settings.</td></tr>
</table></td></tr></table></body></html>"""


def format_from(name: str, email: str) -> str:
    return formataddr((name, email))
