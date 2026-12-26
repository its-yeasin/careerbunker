"""Activity log — the audit trail for automation runs, applications, decisions and errors."""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from app.db import Session

log = logging.getLogger("careerbunker.activity")


def record(
    db: Session,
    *,
    user_id: Optional[str],
    category: str,
    action: str,
    message: str = "",
    level: str = "info",
    actor: str = "system",
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    run_id: Optional[str] = None,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Write an activity log entry inside the caller's transaction."""
    if level in ("warning", "error"):
        log.log(logging.WARNING if level == "warning" else logging.ERROR, "[%s/%s] %s", category, action, message)
    return db.insert(
        "activity_logs",
        {
            "user_id": user_id,
            "actor": actor,
            "category": category,
            "action": action,
            "message": message[:4000],
            "level": level,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "run_id": run_id,
            "data": data or {},
        },
    )  # type: ignore[return-value]
