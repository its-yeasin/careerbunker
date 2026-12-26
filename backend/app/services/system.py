"""System-wide settings stored in the ``system_settings`` key-value table."""
from __future__ import annotations

from typing import Any, Dict

from app.core.config import settings
from app.core.errors import AppError
from app.db import Session
from app.services import plans

GLOBAL_KEY = "global"

DEFAULT_GLOBAL_SETTINGS: Dict[str, Any] = {
    "registration_open": bool(settings.allow_registration),
    "maintenance_mode": False,
    "maintenance_message": "",
    "default_plan": "free",
    "global_auto_apply_enabled": True,
    "discovery_min_interval_minutes": 15,
    "announcement": "",
}


def get_setting(db: Session, key: str, default: Any = None) -> Any:
    row = db.get("system_settings", key, pk="key")
    if row is None:
        return default
    return row.get("value")


def set_setting(db: Session, key: str, value: Any) -> Any:
    existing = db.get("system_settings", key, pk="key")
    if existing is None:
        row = db.insert("system_settings", {"key": key, "value": value})
    else:
        row = db.update("system_settings", key, {"value": value}, pk="key")
    return row.get("value") if row else value


def get_global_settings(db: Session) -> Dict[str, Any]:
    raw = get_setting(db, GLOBAL_KEY, {})
    merged = dict(DEFAULT_GLOBAL_SETTINGS)
    merged["registration_open"] = bool(settings.allow_registration)
    if isinstance(raw, dict):
        for k in DEFAULT_GLOBAL_SETTINGS:
            if k in raw:
                merged[k] = raw[k]
    if merged["default_plan"] not in plans.PLANS:
        merged["default_plan"] = "free"
    return merged


def set_global_settings(db: Session, patch: Dict[str, Any]) -> Dict[str, Any]:
    current = get_global_settings(db)
    raw_stored = get_setting(db, GLOBAL_KEY, {})
    next_stored = dict(raw_stored) if isinstance(raw_stored, dict) else {}

    for k, v in (patch or {}).items():
        if k not in DEFAULT_GLOBAL_SETTINGS:
            continue
        if k in ("registration_open", "maintenance_mode", "global_auto_apply_enabled"):
            next_stored[k] = bool(v)
        elif k in ("maintenance_message", "announcement"):
            next_stored[k] = str(v or "")[:1000]
        elif k == "default_plan":
            plan_key = str(v or "free").strip().lower()
            if plan_key not in plans.PLANS:
                raise AppError(f"Unknown default plan '{plan_key}'.", code="invalid_plan")
            next_stored[k] = plan_key
        elif k == "discovery_min_interval_minutes":
            try:
                mins = int(v)
            except (TypeError, ValueError) as exc:
                raise AppError("discovery_min_interval_minutes must be an integer.", code="invalid_setting") from exc
            if mins < 5 or mins > 10080:
                raise AppError("discovery_min_interval_minutes must be between 5 and 10080.", code="invalid_setting")
            next_stored[k] = mins
        current[k] = next_stored[k]

    set_setting(db, GLOBAL_KEY, next_stored)
    return get_global_settings(db)
