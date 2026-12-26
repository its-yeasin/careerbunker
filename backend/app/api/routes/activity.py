"""User-scoped activity audit log endpoints."""
from __future__ import annotations

from typing import Any, List, Optional

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUser, Page, get_current_user
from app.db import Session, get_db

router = APIRouter(prefix="/activity", tags=["activity"])

BASE_CATEGORIES = (
    "application",
    "auth",
    "automation",
    "discovery",
    "document",
    "error",
    "integration",
    "matching",
    "notification",
    "profile",
)


@router.get("/categories")
def list_categories(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.all("SELECT DISTINCT category FROM activity_logs WHERE user_id = ? ORDER BY category", [user["id"]])
    cats = sorted({*BASE_CATEGORIES, *(r["category"] for r in rows if r.get("category"))})
    return {"items": cats}


@router.get("")
def list_activity(
    category: Optional[str] = Query(None),
    level: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    run_id: Optional[str] = Query(None),
    page: Page = Depends(),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    clauses = ["user_id = ?"]
    params: List[Any] = [user["id"]]
    if category:
        clauses.append("category = ?")
        params.append(category.strip())
    if level:
        clauses.append("level = ?")
        params.append(level.strip())
    if run_id:
        clauses.append("run_id = ?")
        params.append(run_id.strip())
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append(f"({db.ilike('action')} OR {db.ilike('message')})")
        params.extend([like, like])
    where = " WHERE " + " AND ".join(clauses)
    total = int(db.scalar(f"SELECT COUNT(*) FROM activity_logs{where}", params) or 0)
    rows = db.all(
        f"SELECT * FROM activity_logs{where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    )
    return page.wrap(rows, total)
