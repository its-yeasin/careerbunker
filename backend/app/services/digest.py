"""Daily digest emails and upcoming interview reminder background tasks."""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, List

from app.core.config import settings
from app.db import iso, now_iso, session_scope, utcnow
from app.services import mailer, notifications
from app.workers.queue import enqueue, task


def _esc(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


@task("digest.user")
def task_user_digest(payload: Dict[str, Any], ctx) -> None:
    user_id = payload.get("user_id") or ctx.user_id
    if not user_id:
        return
    force = bool(payload.get("force", False))
    with session_scope() as db:
        user = db.get("users", user_id)
        if not user or not user.get("is_active"):
            return
        prefs = notifications.get_automation_settings(db, user_id)
        if not force and not prefs.get("daily_digest"):
            return

        now = utcnow()
        since_24h = iso(now - timedelta(hours=24))
        next_7d = iso(now + timedelta(days=7))
        now_s = iso(now)

        matches = db.all(
            "SELECT uj.id, uj.match_score, j.title, j.company, j.location "
            "FROM user_jobs uj JOIN jobs j ON j.id = uj.job_id "
            "WHERE uj.user_id = ? AND uj.status IN ('new', 'viewed') AND uj.created_at >= ? "
            "ORDER BY uj.match_score DESC, uj.created_at DESC LIMIT 5",
            [user_id, since_24h],
        )
        pending = db.all(
            "SELECT id, company, role_title, status, match_score FROM applications "
            "WHERE user_id = ? AND status IN ('pending_approval', 'needs_manual_action') "
            "ORDER BY updated_at DESC LIMIT 10",
            [user_id],
        )
        interviews = db.all(
            "SELECT i.id, i.round_name, i.scheduled_at, a.company, a.role_title "
            "FROM interviews i JOIN applications a ON a.id = i.application_id "
            "WHERE i.user_id = ? AND i.outcome = 'pending' AND i.scheduled_at >= ? AND i.scheduled_at <= ? "
            "ORDER BY i.scheduled_at ASC LIMIT 5",
            [user_id, now_s, next_7d],
        )

        # Build summary text and HTML
        summary_bits: List[str] = []
        if matches:
            summary_bits.append(f"{len(matches)} new top match(es)")
        if pending:
            summary_bits.append(f"{len(pending)} pending approval(s)")
        if interviews:
            summary_bits.append(f"{len(interviews)} upcoming interview(s)")
        title = "Your daily CareerBunker briefing"
        lead = ", ".join(summary_bits) if summary_bits else "All quiet today — no pending actions."

        text_lines = [title, "", lead]
        html_sections: List[str] = [f"<p style='margin:0 0 16px;line-height:1.5'>{_esc(lead)}</p>"]

        if matches:
            text_lines.append("\nTop new matches:")
            items_html = []
            for m in matches:
                line = f"- {m.get('title')} at {m.get('company')} ({m.get('match_score')}% match)"
                text_lines.append(line)
                items_html.append(f"<li><strong>{_esc(m.get('title') or '')}</strong> at {_esc(m.get('company') or '')} — {m.get('match_score')}%</li>")
            html_sections.append(f"<h3 style='margin:18px 0 8px;font-size:14px'>Top new matches</h3><ul style='margin:0;padding-left:18px'>{''.join(items_html)}</ul>")

        if pending:
            text_lines.append("\nPending applications:")
            items_html = []
            for p in pending:
                line = f"- {p.get('role_title')} at {p.get('company')} [{p.get('status')}]"
                text_lines.append(line)
                items_html.append(f"<li>{_esc(p.get('role_title') or '')} at {_esc(p.get('company') or '')} ({_esc(str(p.get('status') or '').replace('_', ' '))})</li>")
            html_sections.append(f"<h3 style='margin:18px 0 8px;font-size:14px'>Pending approvals</h3><ul style='margin:0;padding-left:18px'>{''.join(items_html)}</ul>")

        if interviews:
            text_lines.append("\nUpcoming interviews:")
            items_html = []
            for iv in interviews:
                line = f"- {iv.get('round_name')} at {iv.get('company')} ({iv.get('scheduled_at')})"
                text_lines.append(line)
                items_html.append(f"<li><strong>{_esc(iv.get('round_name') or '')}</strong> at {_esc(iv.get('company') or '')} — {_esc(iv.get('scheduled_at') or '')}</li>")
            html_sections.append(f"<h3 style='margin:18px 0 8px;font-size:14px'>Upcoming interviews</h3><ul style='margin:0;padding-left:18px'>{''.join(items_html)}</ul>")

        cta_url = f"{settings.public_app_url}/app"
        body_text = "\n".join(text_lines)
        body_html = mailer.branded_html(title, "".join(html_sections), "Open Command Center", cta_url)

        channels: List[str] = []
        if prefs.get("notify_in_app", True):
            channels.append("in_app")
        want_email = bool(prefs.get("notify_email"))
        if want_email:
            channels.append("email")
        if prefs.get("notify_webhook_url"):
            channels.append("webhook")

        if channels:
            n_row = db.insert(
                "notifications",
                {
                    "user_id": user_id,
                    "kind": "digest",
                    "title": title,
                    "body": body_text,
                    "link": "/app",
                    "severity": "info",
                    "data": {"matches": len(matches), "pending": len(pending), "interviews": len(interviews)},
                    "channels": channels,
                },
            )
            if "webhook" in channels and n_row:
                enqueue(db, "notification.deliver", {"notification_id": n_row["id"], "channels": ["webhook"]}, user_id=user_id, priority=25)
        if want_email:
            mailer.send_email(user["email"], f"[CareerBunker] {title}", body_text, body_html)

        db.update("automation_settings", prefs["id"], {"last_digest_at": now_iso()}, user_id=user_id)
        db.insert(
            "automation_runs",
            {
                "user_id": user_id,
                "kind": "digest",
                "trigger": payload.get("trigger") or "schedule",
                "status": "succeeded",
                "finished_at": now_iso(),
                "stats": {"matches": len(matches), "pending": len(pending), "interviews": len(interviews), "emailed": want_email},
            },
        )


@task("reminders.interviews")
def task_interview_reminders(payload: Dict[str, Any], ctx) -> None:
    now = utcnow()
    soon = now + timedelta(hours=24)
    sent = 0
    with session_scope() as db:
        rows = db.all(
            "SELECT * FROM interviews "
            "WHERE reminder_sent_at IS NULL AND outcome = 'pending' "
            "AND scheduled_at IS NOT NULL AND scheduled_at >= ? AND scheduled_at <= ?",
            [iso(now), iso(soon)],
        )
        for iv in rows:
            app_row = db.get("applications", iv["application_id"], user_id=iv["user_id"])
            company = (app_row.get("company") or "employer") if app_row else "employer"
            role = (app_row.get("role_title") or "role") if app_row else "role"
            round_name = iv.get("round_name") or "Interview"
            when = iv.get("scheduled_at") or ""
            loc = f" Location: {iv['location']}." if iv.get("location") else ""
            notifications.notify(
                db,
                iv["user_id"],
                kind="interview",
                title=f"Interview reminder: {round_name} at {company}",
                body=f"Your {round_name} for {role} at {company} is scheduled for {when}.{loc}",
                link="/app/interviews",
                severity="info",
                data={"interview_id": iv["id"], "application_id": iv["application_id"], "scheduled_at": when},
            )
            db.update("interviews", iv["id"], {"reminder_sent_at": now_iso()}, user_id=iv["user_id"])
            sent += 1
        if sent:
            db.insert(
                "automation_runs",
                {
                    "user_id": None,
                    "kind": "reminders",
                    "trigger": "schedule",
                    "status": "succeeded",
                    "finished_at": now_iso(),
                    "stats": {"sent": sent},
                },
            )
