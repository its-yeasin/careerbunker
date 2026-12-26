"""Notifications inbox, unread counter, read-all and test dispatch."""
from __future__ import annotations

from typing import Any, List, Optional

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUser, Page, get_current_user
from app.core.errors import NotFound
from app.db import Session, get_db, now_iso
from app.services import notifications as notif_svc

router = APIRouter(prefix="/notifications", tags=["notifications"])


# ── Static routes MUST precede /{notification_id} ───────────────────────────
@router.get("/unread-count")
def unread_count(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    count = int(
        db.scalar(
            "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND read_at IS NULL",
            [user["id"]],
        )
        or 0
    )
    return {"count": count}


@router.post("/read-all")
def read_all(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    updated = db.execute(
        "UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL",
        [now_iso(), user["id"]],
    )
    return {"ok": True, "count": updated}


@router.post("/test")
def send_test_notification(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    prefs = notif_svc.get_automation_settings(db, user["id"])
    row = notif_svc.notify(
        db,
        user["id"],
        kind="system",
        title="CareerBunker test notification",
        body="This is a test notification verifying your enabled delivery channels.",
        link="/app/settings",
        severity="info",
        force_email=bool(prefs.get("notify_email")),
    )
    return {"ok": True, "channels": row.get("channels") or ["in_app"], "notification_id": row["id"]}


@router.get("")
def list_notifications(
    unread: Optional[bool] = Query(None),
    kind: Optional[str] = Query(None),
    page: Page = Depends(),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    clauses = ["user_id = ?"]
    params: List[Any] = [user["id"]]
    if unread is True:
        clauses.append("read_at IS NULL")
    elif unread is False:
        clauses.append("read_at IS NOT NULL")
    if kind:
        clauses.append("kind = ?")
        params.append(kind.strip())
    where = " WHERE " + " AND ".join(clauses)
    total = int(db.scalar(f"SELECT COUNT(*) FROM notifications{where}", params) or 0)
    rows = db.all(
        f"SELECT * FROM notifications{where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    )
    return page.wrap(rows, total)


# ── Item routes ─────────────────────────────────────────────────────────────
@router.post("/{notification_id}/read")
def mark_read(notification_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get("notifications", notification_id, user_id=user["id"])
    if not row:
        raise NotFound("Notification not found.")
    if not row.get("read_at"):
        db.update("notifications", notification_id, {"read_at": now_iso()}, user_id=user["id"])
    return {"ok": True}


@router.delete("/{notification_id}")
def delete_notification(notification_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    if not db.delete("notifications", notification_id, user_id=user["id"]):
        raise NotFound("Notification not found.")
    return {"ok": True}
