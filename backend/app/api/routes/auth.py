"""Authentication & account management: register, login, rotating refresh sessions,
password reset, email verification, session management, data export, deletion."""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, field_validator

from app.api.deps import CurrentUser, client_ip, get_current_user
from app.core import ratelimit
from app.core.config import settings
from app.core.errors import AppError, Conflict, Forbidden, Unauthorized
from app.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    validate_password_strength,
    verify_password,
)
from app.db import Session, get_db, iso, now_iso, parse_dt, utcnow
from app.services import activity, mailer
from app.services.accounts import provision_user, public_user

router = APIRouter(prefix="/auth", tags=["auth"])
REFRESH_COOKIE = "cb_refresh"


# ── Schemas ─────────────────────────────────────────────────────────────────
def _norm_email(v: str) -> str:
    v = (v or "").strip().lower()
    if "@" not in v or "." not in v.split("@")[-1] or len(v) > 320 or " " in v:
        raise ValueError("Enter a valid email address")
    return v


class RegisterIn(BaseModel):
    email: str
    password: str
    full_name: str = Field("", max_length=200)

    _e = field_validator("email")(lambda cls, v: _norm_email(v))


class LoginIn(BaseModel):
    email: str
    password: str

    _e = field_validator("email")(lambda cls, v: _norm_email(v))


class EmailIn(BaseModel):
    email: str

    _e = field_validator("email")(lambda cls, v: _norm_email(v))


class ResetIn(BaseModel):
    token: str
    password: str


class TokenIn(BaseModel):
    token: str


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str


class UpdateMeIn(BaseModel):
    full_name: Optional[str] = Field(None, max_length=200)
    timezone: Optional[str] = Field(None, max_length=64)
    onboarding_completed: Optional[bool] = None


class DeleteAccountIn(BaseModel):
    password: str
    confirm: str


# ── Helpers ─────────────────────────────────────────────────────────────────
def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=settings.refresh_token_ttl_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/api/auth",
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(REFRESH_COOKIE, path="/api/auth")


def _start_session(db: Session, user: Dict[str, Any], request: Request, response: Response) -> Dict[str, Any]:
    raw = generate_opaque_token(48)
    sess = db.insert(
        "auth_sessions",
        {
            "user_id": user["id"],
            "token_hash": hash_token(raw),
            "user_agent": (request.headers.get("user-agent") or "")[:400],
            "ip_address": client_ip(request),
            "last_used_at": now_iso(),
            "expires_at": iso(utcnow() + timedelta(days=settings.refresh_token_ttl_days)),
        },
    )
    _set_refresh_cookie(response, raw)
    return {
        "access_token": create_access_token(user["id"], user["role"], int(user["token_version"]), sess["id"]),
        "token_type": "bearer",
        "expires_in": settings.access_token_ttl_minutes * 60,
        "user": public_user(user),
    }


def _issue_user_token(db: Session, user_id: str, purpose: str, hours: int) -> str:
    raw = generate_opaque_token(32)
    db.insert(
        "user_tokens",
        {"user_id": user_id, "purpose": purpose, "token_hash": hash_token(raw), "expires_at": iso(utcnow() + timedelta(hours=hours))},
    )
    return raw


def _consume_user_token(db: Session, raw: str, purpose: str) -> Dict[str, Any]:
    row = db.find_one("user_tokens", {"token_hash": hash_token(raw), "purpose": purpose})
    if not row or row["used_at"] or (parse_dt(row["expires_at"]) or utcnow()) < utcnow():
        raise AppError("This link is invalid or has expired.", code="token_invalid")
    db.update("user_tokens", row["id"], {"used_at": now_iso()})
    return row


def _send_verification(db: Session, user: Dict[str, Any]) -> None:
    token = _issue_user_token(db, user["id"], "verify_email", 48)
    link = f"{settings.public_app_url}/verify-email?token={token}"
    mailer.send_email(
        user["email"],
        "Confirm your CareerBunker email",
        f"Welcome to CareerBunker.\n\nConfirm your email: {link}\n\nThis link expires in 48 hours.",
        mailer.branded_html("Confirm your email", "<p>Confirm your address to activate notifications and account recovery.</p>", "Confirm email", link),
    )


# ── Routes ──────────────────────────────────────────────────────────────────
@router.post("/register", status_code=201)
def register(body: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)):
    ratelimit.enforce(f"register:{client_ip(request)}", 10, 3600)
    from app.services import plans, system

    first_user = db.count("users") == 0
    global_cfg = system.get_global_settings(db)
    if not first_user and (not settings.allow_registration or not global_cfg.get("registration_open", True)):
        raise Forbidden("Registration is currently closed.", code="registration_closed")
    problem = validate_password_strength(body.password)
    if problem:
        raise AppError(problem, code="weak_password")
    if db.find_one("users", {"email": body.email}):
        raise Conflict("An account with this email already exists.")
    default_plan = global_cfg.get("default_plan", "free")
    if default_plan not in plans.PLANS:
        default_plan = "free"
    user = db.insert(
        "users",
        {
            "email": body.email,
            "password_hash": hash_password(body.password),
            "full_name": body.full_name.strip(),
            "role": "admin" if first_user else "user",  # first account becomes the platform admin
            "plan": "free" if first_user else default_plan,
            "last_login_at": now_iso(),
        },
    )
    provision_user(db, user)
    activity.record(db, user_id=user["id"], actor="user", category="auth", action="register", message="Account created")
    if settings.email_enabled or settings.is_test:
        _send_verification(db, user)
    return _start_session(db, user, request, response)


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    ratelimit.enforce(f"login:ip:{client_ip(request)}", 30, 900)
    ratelimit.enforce(f"login:email:{body.email}", 10, 900, "Too many sign-in attempts for this account. Try again in 15 minutes.")
    user = db.find_one("users", {"email": body.email})
    if not user or not verify_password(body.password, user["password_hash"]):
        if user:
            activity.record(db, user_id=user["id"], category="auth", action="login_failed", level="warning", message=f"Failed sign-in from {client_ip(request)}")
        raise Unauthorized("Incorrect email or password.", code="invalid_credentials")
    if not user["is_active"]:
        raise Forbidden("This account has been disabled. Contact support.")
    if settings.require_email_verification and not user["email_verified_at"]:
        raise Forbidden("Please verify your email address before signing in.", code="email_unverified")
    user = db.update("users", user["id"], {"last_login_at": now_iso()})
    activity.record(db, user_id=user["id"], actor="user", category="auth", action="login", message=f"Signed in from {client_ip(request)}")
    return _start_session(db, user, request, response)


@router.post("/refresh")
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise Unauthorized("No active session.", code="no_session")
    sess = db.find_one("auth_sessions", {"token_hash": hash_token(raw)})
    if not sess or sess["revoked_at"] or (parse_dt(sess["expires_at"]) or utcnow()) < utcnow():
        _clear_refresh_cookie(response)
        raise Unauthorized("Session expired. Please sign in again.", code="no_session")
    user = db.get("users", sess["user_id"])
    if not user or not user["is_active"]:
        _clear_refresh_cookie(response)
        raise Unauthorized("Account unavailable.", code="no_session")
    # Rotate the refresh token on every use.
    new_raw = generate_opaque_token(48)
    db.update("auth_sessions", sess["id"], {"token_hash": hash_token(new_raw), "last_used_at": now_iso()})
    _set_refresh_cookie(response, new_raw)
    return {
        "access_token": create_access_token(user["id"], user["role"], int(user["token_version"]), sess["id"]),
        "token_type": "bearer",
        "expires_in": settings.access_token_ttl_minutes * 60,
        "user": public_user(user),
    }


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw:
        db.execute("UPDATE auth_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL", [now_iso(), hash_token(raw)])
    _clear_refresh_cookie(response)
    return {"ok": True}


@router.post("/forgot-password")
def forgot_password(body: EmailIn, request: Request, db: Session = Depends(get_db)):
    ratelimit.enforce(f"forgot:{client_ip(request)}", 5, 3600)
    user = db.find_one("users", {"email": body.email})
    if user and user["is_active"]:
        token = _issue_user_token(db, user["id"], "reset_password", 2)
        link = f"{settings.public_app_url}/reset-password?token={token}"
        mailer.send_email(
            user["email"],
            "Reset your CareerBunker password",
            f"Reset your password: {link}\n\nThis link expires in 2 hours. If you didn't request it, ignore this email.",
            mailer.branded_html("Reset your password", "<p>Use the button below within 2 hours. If you didn't request this, you can ignore it.</p>", "Reset password", link),
        )
        activity.record(db, user_id=user["id"], category="auth", action="password_reset_requested")
    return {"ok": True, "message": "If an account exists for that email, a reset link has been sent."}


@router.post("/reset-password")
def reset_password(body: ResetIn, db: Session = Depends(get_db)):
    problem = validate_password_strength(body.password)
    if problem:
        raise AppError(problem, code="weak_password")
    tok = _consume_user_token(db, body.token, "reset_password")
    user = db.get("users", tok["user_id"])
    db.update("users", user["id"], {"password_hash": hash_password(body.password), "token_version": int(user["token_version"]) + 1})
    db.execute("UPDATE auth_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", [now_iso(), user["id"]])
    activity.record(db, user_id=user["id"], category="auth", action="password_reset", message="Password reset; all sessions revoked")
    return {"ok": True}


@router.post("/verify-email")
def verify_email(body: TokenIn, db: Session = Depends(get_db)):
    tok = _consume_user_token(db, body.token, "verify_email")
    db.update("users", tok["user_id"], {"email_verified_at": now_iso()})
    activity.record(db, user_id=tok["user_id"], category="auth", action="email_verified")
    return {"ok": True}


@router.post("/resend-verification")
def resend_verification(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    ratelimit.enforce(f"resend:{user['id']}", 3, 3600)
    if user["email_verified_at"]:
        return {"ok": True, "message": "Email already verified."}
    _send_verification(db, user)
    return {"ok": True, "message": "Verification email sent." if settings.email_enabled else "Email delivery is not configured on this server."}


@router.get("/me")
def me(user: CurrentUser = Depends(get_current_user)):
    return public_user(user)


@router.patch("/me")
def update_me(body: UpdateMeIn, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    values = body.model_dump(exclude_none=True)
    updated = db.update("users", user["id"], values) if values else user
    return public_user(updated)


@router.post("/change-password")
def change_password(body: ChangePasswordIn, request: Request, response: Response, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user["password_hash"]):
        raise AppError("Current password is incorrect.", code="invalid_credentials")
    problem = validate_password_strength(body.new_password)
    if problem:
        raise AppError(problem, code="weak_password")
    user = db.update("users", user["id"], {"password_hash": hash_password(body.new_password), "token_version": int(user["token_version"]) + 1})
    db.execute("UPDATE auth_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", [now_iso(), user["id"]])
    activity.record(db, user_id=user["id"], actor="user", category="auth", action="password_changed", message="Password changed; other sessions revoked")
    return _start_session(db, user, request, response)


@router.get("/sessions")
def list_sessions(request: Request, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.all(
        "SELECT id, user_agent, ip_address, created_at, last_used_at, expires_at FROM auth_sessions "
        "WHERE user_id = ? AND revoked_at IS NULL AND expires_at > ? ORDER BY last_used_at DESC",
        [user["id"], now_iso()],
    )
    current = getattr(request.state, "session_id", None)
    for r in rows:
        r["current"] = r["id"] == current
    return {"items": rows}


@router.delete("/sessions/{session_id}")
def revoke_session(session_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    db.execute("UPDATE auth_sessions SET revoked_at = ? WHERE id = ? AND user_id = ?", [now_iso(), session_id, user["id"]])
    return {"ok": True}


@router.get("/export")
def export_data(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    """GDPR-style export of everything CareerBunker stores about the user."""
    uid = user["id"]
    out: Dict[str, Any] = {"user": public_user(user), "exported_at": now_iso()}
    for table in (
        "candidate_profiles", "experiences", "educations", "skills", "projects", "certifications", "job_preferences",
        "resumes", "cover_letters", "answer_entries", "applications", "application_events", "interviews", "offers",
        "automation_settings", "notifications", "user_jobs",
    ):
        out[table] = db.find(table, {"user_id": uid})
    conns = db.find("platform_connections", {"user_id": uid})
    for c in conns:
        c.pop("secrets_encrypted", None)
    out["platform_connections"] = conns
    return out


@router.delete("/me")
def delete_account(body: DeleteAccountIn, response: Response, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.confirm != "DELETE" or not verify_password(body.password, user["password_hash"]):
        raise AppError("Type DELETE and enter your current password to confirm.", code="confirmation_required")
    if user["role"] == "admin" and db.count("users", {"role": "admin"}) <= 1:
        raise AppError("You are the only administrator. Promote another admin before deleting this account.")
    from app.services import storage

    for f in db.find("stored_files", {"user_id": user["id"]}):
        storage.delete_object(f)
    db.delete("users", user["id"])
    activity.record(db, user_id=None, category="auth", action="account_deleted", message=f"Account {user['email']} deleted by owner")
    _clear_refresh_cookie(response)
    return {"ok": True}
