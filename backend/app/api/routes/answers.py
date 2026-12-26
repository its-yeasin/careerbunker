"""Answer Library CRUD, verification, matching, and grounded drafting routes."""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, get_current_user
from app.core.errors import NotFound
from app.db import Session, get_db
from app.services import activity, answers as answers_svc

router = APIRouter(prefix="/answers", tags=["answers"])


class AnswerCreateIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)
    answer: str = Field("", max_length=5000)
    answer_type: str = Field("text", max_length=32)
    category: str = Field("general", max_length=64)
    platform: str = Field("", max_length=64)
    tags: List[str] = Field(default_factory=list)
    verified: Optional[bool] = None


class AnswerUpdateIn(BaseModel):
    question: Optional[str] = Field(None, min_length=1, max_length=500)
    answer: Optional[str] = Field(None, max_length=5000)
    answer_type: Optional[str] = Field(None, max_length=32)
    category: Optional[str] = Field(None, max_length=64)
    platform: Optional[str] = Field(None, max_length=64)
    tags: Optional[List[str]] = None
    verified: Optional[bool] = None


class VerifyAnswerIn(BaseModel):
    verified: bool = True


class MatchIn(BaseModel):
    questions: List[str] = Field(default_factory=list)
    platform: str = ""


class DraftIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)
    answer_type: str = "text"


# ── Static routes MUST precede /{answer_id} routes ──────────────────────────
@router.get("")
def list_answers(
    q: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    platform: Optional[str] = Query(None),
    verified: Optional[bool] = Query(None),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.find("answer_entries", {"user_id": user["id"]}, order_by="category, created_at")
    categories = sorted({str(r.get("category") or "general") for r in rows})

    filtered = []
    q_low = (q or "").strip().lower()
    cat_low = (category or "").strip().lower()
    plat_low = (platform or "").strip().lower()
    for r in rows:
        if cat_low and str(r.get("category") or "").lower() != cat_low:
            continue
        if plat_low and str(r.get("platform") or "").lower() != plat_low:
            continue
        if verified is not None and bool(r.get("verified")) != verified:
            continue
        if q_low:
            hay = " ".join([
                str(r.get("question") or ""),
                str(r.get("answer") or ""),
                " ".join(str(t) for t in (r.get("tags") or [])),
            ]).lower()
            if q_low not in hay:
                continue
        filtered.append(r)

    return {"items": filtered, "categories": categories}


@router.post("", status_code=201)
def create_answer(body: AnswerCreateIn, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    ans = (body.answer or "").strip()
    is_verified = body.verified if body.verified is not None else bool(ans)
    row = db.insert(
        "answer_entries",
        {
            "user_id": user["id"],
            "question": body.question.strip(),
            "question_key": answers_svc.question_key_for(body.question),
            "answer": ans,
            "answer_type": body.answer_type.strip() or "text",
            "category": body.category.strip().lower() or "general",
            "platform": body.platform.strip().lower(),
            "tags": [str(t).strip() for t in body.tags if str(t).strip()],
            "verified": bool(is_verified),
        },
    )
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="profile",
        action="answer_created",
        message=f"Added answer library entry: {row['question'][:80]}",
        entity_type="answer_entry",
        entity_id=row["id"],
    )
    return row


@router.post("/match")
def match_answers(body: MatchIn, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    items = answers_svc.match_questions(db, user["id"], body.questions, platform=body.platform)
    return {"items": items}


@router.post("/draft")
def draft_answer(body: DraftIn, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return answers_svc.draft_answer(db, user, body.question, answer_type=body.answer_type)


# ── Dynamic /{answer_id} routes ─────────────────────────────────────────────
@router.put("/{answer_id}")
def update_answer(
    answer_id: str,
    body: AnswerUpdateIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing = db.get("answer_entries", answer_id, user_id=user["id"])
    if not existing:
        raise NotFound("Answer entry not found.")

    fields_set = body.model_fields_set
    updates = body.model_dump(exclude_unset=True)
    if "question" in updates and updates["question"] is not None:
        updates["question"] = updates["question"].strip()
        updates["question_key"] = answers_svc.question_key_for(updates["question"])
    if "category" in updates and updates["category"] is not None:
        updates["category"] = updates["category"].strip().lower() or "general"
    if "platform" in updates and updates["platform"] is not None:
        updates["platform"] = updates["platform"].strip().lower()
    if "answer" in updates and updates["answer"] is not None:
        new_ans = updates["answer"].strip()
        updates["answer"] = new_ans
        # Contract: changing answer keeps verified ONLY if body explicitly sets verified
        if new_ans != str(existing.get("answer") or "").strip() and "verified" not in fields_set:
            updates["verified"] = False

    row = db.update("answer_entries", answer_id, updates, user_id=user["id"])
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="profile",
        action="answer_updated",
        message=f"Updated answer library entry: {row['question'][:80]}",
        entity_type="answer_entry",
        entity_id=answer_id,
    )
    return row


@router.delete("/{answer_id}")
def delete_answer(answer_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    if not db.delete("answer_entries", answer_id, user_id=user["id"]):
        raise NotFound("Answer entry not found.")
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="profile",
        action="answer_deleted",
        message="Deleted answer library entry",
        entity_type="answer_entry",
        entity_id=answer_id,
    )
    return {"ok": True}


@router.post("/{answer_id}/verify")
def verify_answer(
    answer_id: str,
    body: VerifyAnswerIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing = db.get("answer_entries", answer_id, user_id=user["id"])
    if not existing:
        raise NotFound("Answer entry not found.")
    row = db.update("answer_entries", answer_id, {"verified": bool(body.verified)}, user_id=user["id"])
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="profile",
        action="answer_verified",
        message=f"Marked answer verified={bool(body.verified)}",
        entity_type="answer_entry",
        entity_id=answer_id,
    )
    return row
