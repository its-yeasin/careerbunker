"""Notification fan-out: in-app inbox, email and webhook (Slack/Discord/custom)."""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from app.core import http
from app.core.config import settings
from app.db import Session, session_scope
from app.services import mailer
from app.workers.queue import enqueue, task

log = logging.getLogger(__name__)


def get_automation_settings(db: Session, user_id: str) -> Dict[str, Any]:
    row = db.find_one("automation_settings", {"user_id": user_id})
    if row is None:
        row = db.insert("automation_settings", {"user_id": user_id, "discovery_interval_minutes": settings.default_discovery_interval_minutes})
    return row  # type: ignore[return-value]


def notify(
    db: Session,
    user_id: str,
    *,
    kind: str,
    title: str,
    body: str = "",
    link: str = "",
    severity: str = "info",
    data: Optional[Dict[str, Any]] = None,
    force_email: bool = False,
) -> Dict[str, Any]:
    """Create an in-app notification and queue email/webhook delivery per the user's preferences."""
    prefs = get_automation_settings(db, user_id)
    channels = ["in_app"]
    want_email = force_email or (prefs.get("notify_email") and kind in ("job_match", "interview", "offer", "application_update", "digest", "automation"))
    if want_email:
        channels.append("email")
    if prefs.get("notify_webhook_url"):
        channels.append("webhook")
    row = db.insert(
        "notifications",
        {
            "user_id": user_id,
            "kind": kind,
            "title": title[:300],
            "body": body,
            "link": link,
            "severity": severity,
            "data": data or {},
            "channels": channels,
        },
    )
    if len(channels) > 1:
        enqueue(db, "notification.deliver", {"notification_id": row["id"], "channels": channels[1:]}, user_id=user_id, priority=20)
    return row  # type: ignore[return-value]


@task("notification.deliver")
def deliver(payload: Dict[str, Any], ctx) -> None:
    with session_scope() as db:
        n = db.get("notifications", payload["notification_id"])
        if not n:
            return
        user = db.get("users", n["user_id"])
        prefs = get_automation_settings(db, n["user_id"])
    if not user:
        return
    link = n["link"]
    abs_link = f"{settings.public_app_url}{link}" if link.startswith("/") else link
    if "email" in payload.get("channels", []):
        body_html = "".join(f"<p style='line-height:1.55;margin:0 0 10px'>{_esc(p)}</p>" for p in (n["body"] or "").split("\n") if p.strip())
        mailer.send_email(
            user["email"],
            f"[CareerBunker] {n['title']}",
            f"{n['title']}\n\n{n['body']}\n\n{abs_link}",
            mailer.branded_html(n["title"], body_html, "Open in CareerBunker" if abs_link else None, abs_link or None),
        )
    if "webhook" in payload.get("channels", []) and prefs.get("notify_webhook_url"):
        url = prefs["notify_webhook_url"]
        text = f"*{n['title']}*\n{n['body']}\n{abs_link}".strip()
        try:
            # Slack & Discord compatible payload (+ structured fields for custom receivers).
            http.request(
                "POST",
                url,
                json_body={"text": text, "content": text[:1900], "kind": n["kind"], "title": n["title"], "body": n["body"], "link": abs_link},
                retries=1,
                timeout=15,
            )
        except http.HttpError as exc:
            log.warning("Webhook delivery failed for user %s: %s", n["user_id"], exc)


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
