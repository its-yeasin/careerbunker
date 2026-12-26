"""Shared FastAPI dependencies: authentication, authorization, pagination."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import Depends, Query, Request

from app.core.errors import Forbidden, Unauthorized
from app.core.security import TokenError, decode_access_token
from app.db import Session, get_db

CurrentUser = Dict[str, Any]


def _bearer(request: Request) -> Optional[str]:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


def get_current_user(request: Request, db: Session = Depends(get_db)) -> CurrentUser:
    token = _bearer(request)
    if not token:
        raise Unauthorized("Authentication required.")
    try:
        payload = decode_access_token(token)
    except TokenError as exc:
        raise Unauthorized("Session expired. Please sign in again.", code="token_invalid") from exc
    user = db.get("users", payload["sub"])
    if not user or not user["is_active"]:
        raise Unauthorized("Account is disabled or no longer exists.")
    if int(user["token_version"]) != int(payload.get("tv", -1)):
        raise Unauthorized("Session revoked. Please sign in again.", code="token_invalid")
    request.state.user_id = user["id"]
    request.state.session_id = payload.get("sid")
    return user


def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if user.get("role") != "admin":
        raise Forbidden("Administrator access required.")
    return user


class Page:
    def __init__(self, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
        self.page = page
        self.page_size = page_size

    @property
    def limit(self) -> int:
        return self.page_size

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    def wrap(self, items, total: int) -> Dict[str, Any]:
        return {
            "items": items,
            "total": total,
            "page": self.page,
            "page_size": self.page_size,
            "pages": max(1, -(-total // self.page_size)),
        }


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else ""
