"""Fixed-window rate limiting shared across processes via the database."""
from __future__ import annotations

import time
from datetime import datetime, timezone

from app.core.config import settings
from app.core.errors import RateLimited
from app.db import iso, session_scope


def hit(key: str, limit: int, window_seconds: int) -> bool:
    """Register one hit for ``key``. Returns True if the request is allowed."""
    bucket = int(time.time() // window_seconds)
    full_key = f"{key}:{bucket}"
    window_end = iso(datetime.fromtimestamp((bucket + 1) * window_seconds, tz=timezone.utc))
    with session_scope() as db:
        db.execute(
            "INSERT INTO rate_limits (key, count, window_end) VALUES (?, 1, ?) "
            "ON CONFLICT (key) DO UPDATE SET count = rate_limits.count + 1",
            [full_key, window_end],
        )
        count = int(db.scalar("SELECT count FROM rate_limits WHERE key = ?", [full_key]) or 0)
    return count <= limit


def enforce(key: str, limit: int, window_seconds: int, message: str = "") -> None:
    if settings.is_test and not key.startswith("test:"):
        return
    if not hit(key, limit, window_seconds):
        raise RateLimited(message or "Too many requests. Please wait a moment and try again.")


def cleanup() -> int:
    from app.db import now_iso

    with session_scope() as db:
        return db.execute("DELETE FROM rate_limits WHERE window_end < ?", [now_iso()])
