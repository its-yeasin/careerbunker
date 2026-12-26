"""Platform connection & submission channel configuration routes."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel

from app.api.deps import CurrentUser, get_current_user
from app.core import crypto, ratelimit
from app.core.errors import AppError, NotFound, PlanLimitExceeded
from app.db import Session, get_db
from app.integrations import registry
from app.services import activity, plans
from app.workers.queue import enqueue

router = APIRouter(prefix="/connections", tags=["connections"])


class ConnectionPutIn(BaseModel):
    enabled: Optional[bool] = None
    config: Optional[Dict[str, Any]] = None
    secrets: Optional[Dict[str, Any]] = None


class ConnectionTestIn(BaseModel):
    config: Optional[Dict[str, Any]] = None
    secrets: Optional[Dict[str, Any]] = None


def _serialize(row: Dict[str, Any]) -> Dict[str, Any]:
    adapter = registry.get_source(row["source_key"])
    secrets = crypto.decrypt_json(row.get("secrets_encrypted"))
    secrets_set = sorted(k for k, v in secrets.items() if v not in (None, ""))
    return {
        "source_key": row["source_key"],
        "enabled": bool(row.get("enabled", True)),
        "status": row.get("status") or "connected",
        "config": row.get("config") or {},
        "secrets_set": secrets_set,
        "last_sync_at": row.get("last_sync_at"),
        "last_success_at": row.get("last_success_at"),
        "last_error": row.get("last_error") or "",
        "jobs_found_total": int(row.get("jobs_found_total") or 0),
        "source": adapter.info() if adapter else None,
    }


def _enabled_discovery_count(db: Session, user_id: str, exclude_key: Optional[str] = None) -> int:
    rows = db.find("platform_connections", {"user_id": user_id, "enabled": True})
    count = 0
    for r in rows:
        sk = r["source_key"]
        if exclude_key and sk == exclude_key:
            continue
        adapter = registry.get_source(sk)
        if adapter and adapter.kind != "channel" and adapter.supports_discovery:
            count += 1
    return count


# ── Static route MUST precede /{source_key} ─────────────────────────────────
@router.get("/sources")
def list_sources():
    return {"items": registry.catalog(include_channels=True)}


@router.get("")
def list_connections(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.find("platform_connections", {"user_id": user["id"]}, order_by="source_key")
    return {"items": [_serialize(r) for r in rows]}


@router.put("/{source_key}")
def upsert_connection(
    source_key: str,
    body: ConnectionPutIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sk = source_key.strip().lower()
    adapter = registry.get_source(sk)
    if adapter is None:
        raise NotFound(f"Unknown source '{source_key}'.")

    uid = user["id"]
    existing = db.find_one("platform_connections", {"user_id": uid, "source_key": sk})
    next_enabled = body.enabled if body.enabled is not None else (bool(existing["enabled"]) if existing else True)

    # Enforce plan connections quota on enabled discovery connections only (not outbound channels).
    if next_enabled and adapter.kind != "channel" and adapter.supports_discovery:
        already_counted = bool(existing and existing.get("enabled"))
        if not already_counted:
            cap = plans.limit(user, "connections")
            current_count = _enabled_discovery_count(db, uid, exclude_key=sk)
            if current_count >= cap:
                raise PlanLimitExceeded(
                    f"Your {plans.plan_for(user)['name']} plan allows {cap} enabled discovery connections. Upgrade or disable another source.",
                    details={"metric": "connections", "limit": cap, "used": current_count},
                )

    next_config = dict(existing.get("config") or {}) if existing else {}
    if body.config is not None:
        next_config = dict(body.config)

    current_secrets = crypto.decrypt_json(existing.get("secrets_encrypted")) if existing else {}
    if body.secrets is not None:
        for k, v in body.secrets.items():
            if v is None:
                current_secrets.pop(k, None)
            elif str(v) != "":
                current_secrets[k] = str(v)
    secrets_enc = crypto.encrypt_json(current_secrets) if current_secrets else None

    status = "connected" if next_enabled else "disabled"
    if existing:
        row = db.update(
            "platform_connections",
            existing["id"],
            {
                "enabled": next_enabled,
                "status": status,
                "config": next_config,
                "secrets_encrypted": secrets_enc,
                "last_error": "" if not next_enabled else (existing.get("last_error") or ""),
            },
            user_id=uid,
        )
    else:
        row = db.insert(
            "platform_connections",
            {
                "user_id": uid,
                "source_key": sk,
                "enabled": next_enabled,
                "status": status,
                "config": next_config,
                "secrets_encrypted": secrets_enc,
            },
        )
    activity.record(
        db,
        user_id=uid,
        actor="user",
        category="integration",
        action="connection_updated",
        message=f"{'Enabled' if next_enabled else 'Disabled'} {adapter.name}",
        entity_type="platform_connection",
        entity_id=row["id"],
        data={"source_key": sk, "enabled": next_enabled},
    )
    return _serialize(row)


@router.delete("/{source_key}")
def delete_connection(source_key: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    sk = source_key.strip().lower()
    existing = db.find_one("platform_connections", {"user_id": user["id"], "source_key": sk})
    if existing:
        db.delete("platform_connections", existing["id"], user_id=user["id"])
        activity.record(
            db,
            user_id=user["id"],
            actor="user",
            category="integration",
            action="connection_deleted",
            message=f"Removed connection {sk}",
            data={"source_key": sk},
        )
    return {"ok": True}


@router.post("/{source_key}/test")
def test_connection(
    source_key: str,
    body: Optional[ConnectionTestIn] = Body(default=None),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sk = source_key.strip().lower()
    adapter = registry.get_source(sk)
    if adapter is None:
        raise NotFound(f"Unknown source '{source_key}'.")
    existing = db.find_one("platform_connections", {"user_id": user["id"], "source_key": sk})
    cfg = dict(existing.get("config") or {}) if existing else {}
    sec = crypto.decrypt_json(existing.get("secrets_encrypted")) if existing else {}
    if body:
        if body.config is not None:
            cfg.update(body.config)
        if body.secrets is not None:
            for k, v in body.secrets.items():
                if v not in (None, ""):
                    sec[k] = str(v)
    result = adapter.test(cfg, sec)
    return {
        "ok": bool(result.get("ok")),
        "message": str(result.get("message") or ""),
        "sample": list(result.get("sample") or []),
    }


@router.post("/{source_key}/sync")
def sync_connection(source_key: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    ratelimit.enforce(f"sync:{user['id']}:{source_key}", 10, 300)
    sk = source_key.strip().lower()
    adapter = registry.get_source(sk)
    if adapter is None:
        raise NotFound(f"Unknown source '{source_key}'.")
    if not adapter.supports_discovery:
        raise AppError(f"{adapter.name} does not support automated discovery sync.", code="unsupported_source", status_code=400)
    conn = db.find_one("platform_connections", {"user_id": user["id"], "source_key": sk})
    if not conn or not conn.get("enabled"):
        raise AppError(f"Enable {adapter.name} before syncing.", code="connection_disabled", status_code=400)
    task_row = enqueue(
        db,
        "discovery.user",
        {"user_id": user["id"], "source_key": sk, "trigger": "manual"},
        user_id=user["id"],
        priority=25,
        dedupe_key=f"discovery.user:{user['id']}:{sk}",
    )
    if task_row is None:
        existing_task = db.one(
            "SELECT id FROM tasks WHERE dedupe_key = ? AND status IN ('queued', 'running') LIMIT 1",
            [f"discovery.user:{user['id']}:{sk}"],
        )
        return {"task_id": existing_task["id"] if existing_task else None, "already_queued": True}
    return {"task_id": task_row["id"]}
