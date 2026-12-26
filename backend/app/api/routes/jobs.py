"""Jobs discovery inbox, stats, facets, bulk operations, import, and rematch routes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, Page, get_current_user
from app.core.errors import AppError, NotFound
from app.db import Session, get_db, iso, now_iso, utcnow
from app.integrations import registry
from app.services import activity, jobs as jobs_svc, matching, notifications, profile as profile_svc

router = APIRouter(prefix="/jobs", tags=["jobs"])

VALID_STATUSES = ("new", "viewed", "saved", "shortlisted", "queued", "applied", "dismissed", "archived")
VALID_PRIORITIES = ("low", "normal", "high", "urgent")


class JobPatchIn(BaseModel):
    status: Optional[str] = None
    priority: Optional[str] = None
    labels: Optional[List[str]] = None
    category: Optional[str] = Field(None, max_length=120)
    notes: Optional[str] = Field(None, max_length=10000)


class BulkIn(BaseModel):
    ids: List[str] = Field(..., min_length=1, max_length=200)
    action: str
    value: Optional[Any] = None


class ImportJobIn(BaseModel):
    url: Optional[str] = None
    title: Optional[str] = Field(None, max_length=500)
    company: Optional[str] = Field(None, max_length=300)
    location: Optional[str] = Field(None, max_length=300)
    description: Optional[str] = None
    apply_url: Optional[str] = None
    apply_email: Optional[str] = Field(None, max_length=320)
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    salary_currency: Optional[str] = Field(None, max_length=8)
    remote_type: Optional[str] = None
    employment_type: Optional[str] = None
    seniority: Optional[str] = None
    tags: Optional[List[str]] = None


def _source_name(key: str) -> str:
    adapter = registry.get_source(key)
    return adapter.name if adapter else key.replace("_", " ").title()


def _fetch_jobs_map(db: Session, job_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    ids = list({j for j in job_ids if j})
    if not ids:
        return {}
    ph = ", ".join("?" for _ in ids)
    rows = db.all(f"SELECT * FROM jobs WHERE id IN ({ph})", ids)
    return {r["id"]: r for r in rows}


def _fetch_apps_map(db: Session, user_id: str, user_job_ids: List[str]) -> Dict[str, str]:
    ids = list({u for u in user_job_ids if u})
    if not ids:
        return {}
    ph = ", ".join("?" for _ in ids)
    rows = db.all(
        f"SELECT id, user_job_id FROM applications WHERE user_id = ? AND user_job_id IN ({ph}) ORDER BY created_at DESC",
        [user_id, *ids],
    )
    out: Dict[str, str] = {}
    for r in rows:
        if r.get("user_job_id") and r["user_job_id"] not in out:
            out[r["user_job_id"]] = r["id"]
    return out


# ── Static routes MUST precede /{job_id} ────────────────────────────────────
@router.get("/facets")
def facets(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    prefs = db.find_one("job_preferences", {"user_id": uid}) or {}
    min_score = int(prefs.get("min_match_score") or 55)

    ujs = db.all(
        "SELECT job_id, status, match_score, labels, category FROM user_jobs WHERE user_id = ?",
        [uid],
    )
    jobs_map = _fetch_jobs_map(db, [u["job_id"] for u in ujs])

    source_counts: Dict[str, int] = {}
    labels_set: set[str] = set()
    categories_set: set[str] = set()
    counts = {
        "new": 0,
        "saved": 0,
        "shortlisted": 0,
        "queued": 0,
        "applied": 0,
        "dismissed": 0,
        "recommended": 0,
    }
    for uj in ujs:
        st = uj.get("status") or "new"
        if st in counts:
            counts[st] += 1
        elif st == "archived":
            counts["dismissed"] += 1
        if st in ("new", "viewed") and int(uj.get("match_score") or 0) >= min_score:
            counts["recommended"] += 1
        for lbl in uj.get("labels") or []:
            if lbl:
                labels_set.add(str(lbl))
        if uj.get("category"):
            categories_set.add(str(uj["category"]))
        job = jobs_map.get(uj["job_id"])
        if job and job.get("source"):
            sk = job["source"]
            source_counts[sk] = source_counts.get(sk, 0) + 1

    sources = [
        {"key": k, "name": _source_name(k), "count": v}
        for k, v in sorted(source_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    return {
        "sources": sources,
        "labels": sorted(labels_set),
        "categories": sorted(categories_set),
        "counts": counts,
    }


@router.get("/stats")
def stats(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    prefs = db.find_one("job_preferences", {"user_id": uid}) or {}
    min_score = int(prefs.get("min_match_score") or 55)

    ujs = db.all("SELECT job_id, status, match_score, created_at FROM user_jobs WHERE user_id = ?", [uid])
    jobs_map = _fetch_jobs_map(db, [u["job_id"] for u in ujs])

    today_start = iso(datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)) or ""
    source_counts: Dict[str, int] = {}
    trend_counts: Dict[str, int] = {}
    today = utcnow().date()
    for d in range(13, -1, -1):
        trend_counts[(today - timedelta(days=d)).isoformat()] = 0

    new_today = 0
    recommended = 0
    scores: List[int] = []
    for uj in ujs:
        created = str(uj.get("created_at") or "")
        if created >= today_start:
            new_today += 1
        day = created[:10]
        if day in trend_counts:
            trend_counts[day] += 1
        score = int(uj.get("match_score") or 0)
        if score > 0:
            scores.append(score)
        if uj.get("status") in ("new", "viewed") and score >= min_score:
            recommended += 1
        job = jobs_map.get(uj["job_id"])
        if job and job.get("source"):
            sk = job["source"]
            source_counts[sk] = source_counts.get(sk, 0) + 1

    by_source = [
        {"key": k, "name": _source_name(k), "count": v}
        for k, v in sorted(source_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    trend = [{"date": d, "count": trend_counts[d]} for d in sorted(trend_counts)]
    avg_score = int(round(sum(scores) / len(scores))) if scores else 0
    return {
        "total": len(ujs),
        "new_today": new_today,
        "recommended": recommended,
        "avg_score": avg_score,
        "by_source": by_source,
        "trend": trend,
    }


@router.post("/bulk")
def bulk_action(body: BulkIn, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    action = body.action.strip().lower()
    valid_actions = ("save", "shortlist", "dismiss", "archive", "restore", "queue", "label", "priority", "category")
    if action not in valid_actions:
        raise AppError(f"Unsupported bulk action '{action}'.", code="validation_error", status_code=422)

    updated = 0
    ts = now_iso()
    for target_id in body.ids:
        found = jobs_svc.get_user_job(db, uid, target_id)
        if not found:
            continue
        uj, _job = found
        if action == "save":
            db.update("user_jobs", uj["id"], {"status": "saved", "saved_at": uj.get("saved_at") or ts}, user_id=uid)
        elif action == "shortlist":
            db.update("user_jobs", uj["id"], {"status": "shortlisted", "saved_at": uj.get("saved_at") or ts}, user_id=uid)
        elif action == "dismiss":
            db.update("user_jobs", uj["id"], {"status": "dismissed", "dismissed_at": ts}, user_id=uid)
        elif action == "archive":
            db.update("user_jobs", uj["id"], {"status": "archived", "dismissed_at": ts}, user_id=uid)
        elif action == "restore":
            db.update("user_jobs", uj["id"], {"status": "new", "dismissed_at": None}, user_id=uid)
        elif action == "priority":
            prio = str(body.value or "normal").strip().lower()
            if prio not in VALID_PRIORITIES:
                raise AppError("priority must be low, normal, high, or urgent.", code="validation_error", status_code=422)
            db.update("user_jobs", uj["id"], {"priority": prio}, user_id=uid)
        elif action == "category":
            db.update("user_jobs", uj["id"], {"category": str(body.value or "").strip()[:120] or None}, user_id=uid)
        elif action == "label":
            lbl = str(body.value or "").strip()
            if not lbl:
                continue
            labels = list(uj.get("labels") or [])
            if lbl not in labels:
                labels.append(lbl)
            db.update("user_jobs", uj["id"], {"labels": labels}, user_id=uid)
        elif action == "queue":
            try:
                from app.services.applications import create_application  # type: ignore
            except ImportError as exc:
                raise AppError("Applications module is not available yet.", code="unavailable", status_code=503) from exc
            create_application(db, user, user_job_id=uj["id"], mode="approval", trigger="user")
        updated += 1

    activity.record(
        db,
        user_id=uid,
        actor="user",
        category="automation" if action == "queue" else "discovery",
        action=f"bulk_{action}",
        message=f"Bulk action '{action}' updated {updated} job(s)",
        data={"action": action, "updated": updated},
    )
    return {"updated": updated}


@router.post("/import")
def import_job_route(body: ImportJobIn, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    fields = body.model_dump(exclude_none=True)
    url = fields.pop("url", None)
    uj, job = jobs_svc.import_job(db, user, url=url, fields=fields)
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="discovery",
        action="job_imported",
        message=f"Imported {job.get('title')} at {job.get('company') or 'Unknown'}",
        entity_type="user_job",
        entity_id=uj["id"],
    )
    app_id = _fetch_apps_map(db, user["id"], [uj["id"]]).get(uj["id"])
    return jobs_svc.serialize_user_job(uj, job, detail=True, application_id=app_id)


# ── List & item routes ──────────────────────────────────────────────────────
@router.get("")
def list_jobs(
    view: str = Query("discovery"),
    q: Optional[str] = None,
    source: Optional[str] = None,
    remote: Optional[str] = None,
    min_score: Optional[int] = Query(None, ge=0, le=100),
    status: Optional[str] = None,
    priority: Optional[str] = None,
    label: Optional[str] = None,
    category: Optional[str] = None,
    posted_within: Optional[int] = Query(None, ge=1, le=365),
    sort: str = Query("score"),
    page: Page = Depends(),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uid = user["id"]
    prefs = db.find_one("job_preferences", {"user_id": uid}) or {}
    pref_min_score = int(prefs.get("min_match_score") or 55)

    clauses = ["user_id = ?"]
    params: List[Any] = [uid]

    view_l = (view or "discovery").lower()
    if status:
        clauses.append("status = ?")
        params.append(status.strip().lower())
    elif view_l == "discovery":
        clauses.append("status NOT IN ('dismissed', 'archived')")
    elif view_l == "recommended":
        clauses.append("status IN ('new', 'viewed') AND match_score >= ?")
        params.append(pref_min_score)
    elif view_l == "saved":
        clauses.append("status IN ('saved', 'shortlisted')")
    elif view_l == "shortlisted":
        clauses.append("status = 'shortlisted'")
    elif view_l == "dismissed":
        clauses.append("status IN ('dismissed', 'archived')")
    elif view_l == "applied":
        clauses.append("status = 'applied'")
    # view == "all" adds no status filter.

    if min_score is not None:
        clauses.append("match_score >= ?")
        params.append(int(min_score))
    if priority:
        clauses.append("priority = ?")
        params.append(priority.strip().lower())
    if category:
        clauses.append("category = ?")
        params.append(category.strip())

    ujs = db.all(f"SELECT * FROM user_jobs WHERE {' AND '.join(clauses)}", params)
    jobs_map = _fetch_jobs_map(db, [u["job_id"] for u in ujs])

    # Apply job-table & JSON-field filters in Python to stay portable across SQLite/Postgres without alias issues.
    q_low = (q or "").strip().lower()
    src_low = (source or "").strip().lower()
    rem_low = (remote or "").strip().lower()
    lbl_low = (label or "").strip().lower()
    posted_cutoff = iso(utcnow() - timedelta(days=int(posted_within))) if posted_within else None

    filtered: List[tuple[Dict[str, Any], Dict[str, Any]]] = []
    for uj in ujs:
        job = jobs_map.get(uj["job_id"])
        if not job:
            continue
        if src_low and (job.get("source") or "").lower() != src_low:
            continue
        if rem_low and (job.get("remote_type") or "").lower() != rem_low:
            continue
        if lbl_low and not any(str(x).lower() == lbl_low for x in (uj.get("labels") or [])):
            continue
        if posted_cutoff:
            pdate = job.get("posted_at") or uj.get("created_at") or ""
            if str(pdate) < posted_cutoff:
                continue
        if q_low:
            hay = " ".join(
                [
                    str(job.get("title") or ""),
                    str(job.get("company") or ""),
                    str(job.get("location") or ""),
                    str(job.get("description") or ""),
                    " ".join(str(t) for t in (job.get("tags") or [])),
                ]
            ).lower()
            if q_low not in hay:
                continue
        filtered.append((uj, job))

    sort_l = (sort or "score").lower()
    if sort_l == "newest":
        filtered.sort(key=lambda pair: str(pair[0].get("created_at") or ""), reverse=True)
    elif sort_l == "posted":
        filtered.sort(key=lambda pair: str(pair[1].get("posted_at") or pair[0].get("created_at") or ""), reverse=True)
    elif sort_l == "company":
        filtered.sort(key=lambda pair: (str(pair[1].get("company") or "").lower(), -int(pair[0].get("match_score") or 0)))
    else:
        filtered.sort(
            key=lambda pair: (int(pair[0].get("match_score") or 0), str(pair[1].get("posted_at") or pair[0].get("created_at") or "")),
            reverse=True,
        )

    total = len(filtered)
    sliced = filtered[page.offset : page.offset + page.limit]
    apps_map = _fetch_apps_map(db, uid, [u["id"] for u, _ in sliced])
    items = [jobs_svc.serialize_user_job(u, j, detail=False, application_id=apps_map.get(u["id"])) for u, j in sliced]
    return page.wrap(items, total)


@router.get("/{job_id}")
def get_job_detail(job_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    found = jobs_svc.get_user_job(db, user["id"], job_id)
    if not found:
        raise NotFound("Job not found.")
    uj, job = found
    if uj.get("status") == "new":
        uj = db.update("user_jobs", uj["id"], {"status": "viewed"}, user_id=user["id"]) or uj
    app_id = _fetch_apps_map(db, user["id"], [uj["id"]]).get(uj["id"])
    return jobs_svc.serialize_user_job(uj, job, detail=True, application_id=app_id)


@router.patch("/{job_id}")
def patch_job(job_id: str, body: JobPatchIn, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    found = jobs_svc.get_user_job(db, uid, job_id)
    if not found:
        raise NotFound("Job not found.")
    uj, job = found
    updates = body.model_dump(exclude_unset=True)
    if "status" in updates and updates["status"] is not None:
        st = str(updates["status"]).strip().lower()
        if st not in VALID_STATUSES:
            raise AppError(f"status must be one of {', '.join(VALID_STATUSES)}.", code="validation_error", status_code=422)
        updates["status"] = st
        if st in ("saved", "shortlisted") and not uj.get("saved_at"):
            updates["saved_at"] = now_iso()
        if st in ("dismissed", "archived"):
            updates["dismissed_at"] = now_iso()
        elif st in ("new", "viewed", "saved", "shortlisted"):
            updates["dismissed_at"] = None
    if "priority" in updates and updates["priority"] is not None:
        prio = str(updates["priority"]).strip().lower()
        if prio not in VALID_PRIORITIES:
            raise AppError(f"priority must be one of {', '.join(VALID_PRIORITIES)}.", code="validation_error", status_code=422)
        updates["priority"] = prio
    if "labels" in updates and updates["labels"] is not None:
        updates["labels"] = [str(x).strip()[:40] for x in updates["labels"] if str(x).strip()][:20]
    if updates:
        uj = db.update("user_jobs", uj["id"], updates, user_id=uid) or uj
    app_id = _fetch_apps_map(db, uid, [uj["id"]]).get(uj["id"])
    return jobs_svc.serialize_user_job(uj, job, detail=True, application_id=app_id)


@router.post("/{job_id}/rematch")
def rematch_job(job_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    found = jobs_svc.get_user_job(db, uid, job_id)
    if not found:
        raise NotFound("Job not found.")
    uj, job = found
    full_profile = profile_svc.get_full_profile(db, uid)
    prefs = db.find_one("job_preferences", {"user_id": uid}) or db.insert("job_preferences", {"user_id": uid})
    auto_cfg = notifications.get_automation_settings(db, uid)
    scored = matching.score_job_with_ai(full_profile, prefs, job, use_ai=bool(auto_cfg.get("use_ai_matching", True)))
    uj = db.update(
        "user_jobs",
        uj["id"],
        {
            "match_score": scored["score"],
            "match_breakdown": scored["breakdown"],
            "match_reasons": scored["reasons"],
            "match_gaps": scored["gaps"],
            "match_engine": scored["engine"],
            "match_summary": scored["summary"],
        },
        user_id=uid,
    ) or uj
    app_id = _fetch_apps_map(db, uid, [uj["id"]]).get(uj["id"])
    return jobs_svc.serialize_user_job(uj, job, detail=True, application_id=app_id)
