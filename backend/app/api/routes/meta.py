"""Public instance metadata endpoint."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.config import settings
from app.db import Session, get_db
from app.services import ai, plans, system

router = APIRouter(tags=["meta"])


def _sources_count() -> int:
    try:
        from app.integrations import registry  # type: ignore[attr-defined]

        catalog = registry.catalog()
        return len(catalog) if catalog is not None else 18
    except Exception:
        return 18


@router.get("/meta")
def get_meta(db: Session = Depends(get_db)):
    global_cfg = system.get_global_settings(db)
    reg_open = bool(settings.allow_registration and global_cfg.get("registration_open", True))
    return {
        "app_name": settings.app_name,
        "tagline": settings.tagline,
        "version": settings.version,
        "environment": settings.environment,
        "registration_open": reg_open,
        "email_enabled": bool(settings.email_enabled),
        "ai": ai.status(),
        "plans": [
            {
                "key": key,
                "name": info["name"],
                "price_monthly": info["price_monthly"],
                "limits": info["limits"],
                "features": info["features"],
            }
            for key, info in plans.PLANS.items()
        ],
        "sources_count": _sources_count(),
    }
