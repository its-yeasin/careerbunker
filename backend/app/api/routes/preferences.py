"""Job preferences routes — updates trigger a deduplicated matching re-score task."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, get_current_user
from app.core.errors import AppError
from app.db import Session, get_db
from app.services import activity
from app.workers import queue

router = APIRouter(prefix="/preferences", tags=["preferences"])

_REMOTE_PREFS = {"remote", "hybrid", "onsite", "any"}


class PreferencesIn(BaseModel):
    target_titles: Optional[List[str]] = None
    keywords: Optional[List[str]] = None
    excluded_keywords: Optional[List[str]] = None
    locations: Optional[List[str]] = None
    remote_preference: Optional[str] = None
    employment_types: Optional[List[str]] = None
    seniority_levels: Optional[List[str]] = None
    min_salary: Optional[int] = Field(None, ge=0)
    salary_currency: Optional[str] = Field(None, max_length=10)
    industries: Optional[List[str]] = None
    preferred_companies: Optional[List[str]] = None
    excluded_companies: Optional[List[str]] = None
    needs_visa_sponsorship: Optional[bool] = None
    timezones: Optional[List[str]] = None
    min_match_score: Optional[int] = Field(None, ge=0, le=100)
    max_job_age_days: Optional[int] = Field(None, ge=1, le=365)


def _get_or_create(db: Session, user_id: str) -> Dict[str, Any]:
    row = db.find_one("job_preferences", {"user_id": user_id})
    if not row:
        row = db.insert("job_preferences", {"user_id": user_id})
    return row  # type: ignore[return-value]


@router.get("")
def get_preferences(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return _get_or_create(db, user["id"])


@router.put("")
def update_preferences(body: PreferencesIn, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _get_or_create(db, user["id"])
    values = body.model_dump(exclude_unset=True)
    if "remote_preference" in values and values["remote_preference"] is not None:
        rp = str(values["remote_preference"]).strip().lower()
        if rp not in _REMOTE_PREFS:
            raise AppError(f"remote_preference must be one of {sorted(_REMOTE_PREFS)}.", code="invalid_preference")
        values["remote_preference"] = rp

    updated = db.update("job_preferences", row["id"], values, user_id=user["id"]) if values else row
    queue.enqueue(
        db,
        "matching.user",
        {"user_id": user["id"]},
        user_id=user["id"],
        dedupe_key=f"matching:{user['id']}",
    )
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="profile",
        action="preferences_updated",
        message="Updated job preferences and queued matching re-score",
        entity_type="job_preferences",
        entity_id=row["id"],
    )
    return updated
