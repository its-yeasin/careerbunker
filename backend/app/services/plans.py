"""Subscription plans and usage metering.

Plans are defined in code so limits are enforced consistently.  Billing
providers (e.g. Stripe) can later flip ``users.plan``; nothing else changes.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from app.core.errors import PlanLimitExceeded
from app.db import Session

PLANS: Dict[str, Dict[str, Any]] = {
    "free": {
        "name": "Recruit",
        "price_monthly": 0,
        "limits": {
            "resumes": 3,
            "ai_generations_per_day": 15,
            "connections": 4,
            "applications_per_day": 10,
            "min_discovery_interval_minutes": 120,
        },
        "features": ["Job discovery from public APIs & feeds", "Local AI matching", "Application tracker", "3 resumes"],
    },
    "pro": {
        "name": "Operator",
        "price_monthly": 19,
        "limits": {
            "resumes": 25,
            "ai_generations_per_day": 200,
            "connections": 20,
            "applications_per_day": 40,
            "min_discovery_interval_minutes": 30,
        },
        "features": ["Everything in Recruit", "LLM-powered matching & cover letters", "Email inbox ingestion", "Approval & auto-apply modes"],
    },
    "team": {
        "name": "Command",
        "price_monthly": 49,
        "limits": {
            "resumes": 100,
            "ai_generations_per_day": 1000,
            "connections": 50,
            "applications_per_day": 100,
            "min_discovery_interval_minutes": 15,
        },
        "features": ["Everything in Operator", "Priority discovery cadence", "Webhook integrations", "Admin-grade logs"],
    },
}


def plan_for(user: Dict[str, Any]) -> Dict[str, Any]:
    return PLANS.get(user.get("plan") or "free", PLANS["free"])


def limit(user: Dict[str, Any], key: str) -> int:
    if user.get("role") == "admin":
        if key == "min_discovery_interval_minutes":
            return 5
        return 10**9
    return int(plan_for(user)["limits"].get(key, 0))


def _period(kind: str = "day") -> str:
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%d") if kind == "day" else now.strftime("%Y-%m")


def usage(db: Session, user_id: str, metric: str, period_kind: str = "day") -> int:
    row = db.find_one("usage_counters", {"user_id": user_id, "metric": metric, "period": _period(period_kind)})
    return int(row["count"]) if row else 0


def consume(db: Session, user: Dict[str, Any], metric: str, limit_key: str, amount: int = 1, period_kind: str = "day") -> None:
    """Increment a usage counter, raising PlanLimitExceeded if it would exceed the plan limit."""
    from app.db import now_iso

    cap = limit(user, limit_key)
    period = _period(period_kind)
    current = usage(db, user["id"], metric, period_kind)
    if current + amount > cap:
        raise PlanLimitExceeded(
            f"Your {plan_for(user)['name']} plan allows {cap} {metric.replace('_', ' ')} per {period_kind}. Upgrade for more.",
            details={"metric": metric, "limit": cap, "used": current},
        )
    ts = now_iso()
    db.execute(
        "INSERT INTO usage_counters (id, user_id, metric, period, count, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (user_id, metric, period) DO UPDATE SET count = usage_counters.count + ?, updated_at = ?",
        [__import__("uuid").uuid4().hex, user["id"], metric, period, amount, ts, ts, amount, ts],
    )
