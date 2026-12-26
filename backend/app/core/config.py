"""Application configuration.

All settings come from environment variables (optionally loaded from a `.env`
file at the repository root).  CareerBunker owns its own database, auth,
storage, queue and workers — nothing depends on any other project.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

BACKEND_DIR = Path(__file__).resolve().parents[2]  # backend/
ROOT_DIR = BACKEND_DIR.parent


def _load_env_file() -> None:
    path = Path(os.environ.get("CAREERBUNKER_ENV_FILE", str(ROOT_DIR / ".env")))
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        os.environ.setdefault(key, value)


_load_env_file()


def _env(name: str, default: Optional[str] = None) -> Optional[str]:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def _bool(name: str, default: bool) -> bool:
    v = _env(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    v = _env(name)
    try:
        return int(v) if v is not None else default
    except ValueError:
        return default


def _list(name: str, default: List[str]) -> List[str]:
    v = _env(name)
    if v is None:
        return list(default)
    return [p.strip() for p in v.split(",") if p.strip()]


@dataclass
class Settings:
    # ── General ──────────────────────────────────────────────────────────
    app_name: str = "CareerBunker"
    tagline: str = "Your Career Command Center."
    version: str = "1.0.0"
    environment: str = field(default_factory=lambda: _env("ENVIRONMENT", "development"))
    public_app_url: str = field(default_factory=lambda: _env("PUBLIC_APP_URL", "http://localhost:8000").rstrip("/"))
    cors_origins: List[str] = field(default_factory=lambda: _list("CORS_ORIGINS", []))
    serve_frontend: bool = field(default_factory=lambda: _bool("SERVE_FRONTEND", True))
    frontend_dir: str = field(default_factory=lambda: _env("FRONTEND_DIR", str(ROOT_DIR / "frontend")))

    # ── Security ─────────────────────────────────────────────────────────
    secret_key: str = field(default_factory=lambda: _env("SECRET_KEY", "dev-insecure-change-me-0000000000000000000000"))
    encryption_key: Optional[str] = field(default_factory=lambda: _env("ENCRYPTION_KEY"))
    access_token_ttl_minutes: int = field(default_factory=lambda: _int("ACCESS_TOKEN_TTL_MINUTES", 15))
    refresh_token_ttl_days: int = field(default_factory=lambda: _int("REFRESH_TOKEN_TTL_DAYS", 30))
    cookie_secure: bool = field(default_factory=lambda: _bool("COOKIE_SECURE", False))
    allow_registration: bool = field(default_factory=lambda: _bool("ALLOW_REGISTRATION", True))
    require_email_verification: bool = field(default_factory=lambda: _bool("REQUIRE_EMAIL_VERIFICATION", False))

    # ── Database ─────────────────────────────────────────────────────────
    # sqlite:///path/to/file.db  (default; WAL mode)  or  postgresql://user:pass@host:5432/db
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", f"sqlite:///{BACKEND_DIR / 'var' / 'careerbunker.db'}"))

    # ── Background processing ────────────────────────────────────────────
    # When true, the API process also runs the worker loop in a background thread (single-box installs).
    embedded_worker: bool = field(default_factory=lambda: _bool("EMBEDDED_WORKER", False))
    worker_concurrency: int = field(default_factory=lambda: _int("WORKER_CONCURRENCY", 4))
    worker_poll_seconds: int = field(default_factory=lambda: _int("WORKER_POLL_SECONDS", 2))
    scheduler_tick_seconds: int = field(default_factory=lambda: _int("SCHEDULER_TICK_SECONDS", 60))
    default_discovery_interval_minutes: int = field(default_factory=lambda: _int("DEFAULT_DISCOVERY_INTERVAL_MINUTES", 120))
    job_retention_days: int = field(default_factory=lambda: _int("JOB_RETENTION_DAYS", 120))
    log_retention_days: int = field(default_factory=lambda: _int("LOG_RETENTION_DAYS", 90))

    # ── Outbound HTTP (job discovery) ────────────────────────────────────
    http_user_agent: str = field(
        default_factory=lambda: _env(
            "HTTP_USER_AGENT", "CareerBunkerBot/1.0 (+https://careerbunker.app/bot; job discovery; respects robots.txt)"
        )
    )
    http_timeout_seconds: int = field(default_factory=lambda: _int("HTTP_TIMEOUT_SECONDS", 20))

    # ── Storage ──────────────────────────────────────────────────────────
    storage_backend: str = field(default_factory=lambda: _env("STORAGE_BACKEND", "local"))  # local|s3
    storage_local_path: str = field(default_factory=lambda: _env("STORAGE_LOCAL_PATH", str(BACKEND_DIR / "var" / "storage")))
    s3_bucket: Optional[str] = field(default_factory=lambda: _env("S3_BUCKET"))
    s3_region: str = field(default_factory=lambda: _env("S3_REGION", "us-east-1"))
    s3_endpoint_url: Optional[str] = field(default_factory=lambda: _env("S3_ENDPOINT_URL"))
    s3_access_key_id: Optional[str] = field(default_factory=lambda: _env("S3_ACCESS_KEY_ID"))
    s3_secret_access_key: Optional[str] = field(default_factory=lambda: _env("S3_SECRET_ACCESS_KEY"))
    max_upload_mb: int = field(default_factory=lambda: _int("MAX_UPLOAD_MB", 10))

    # ── Email (SMTP) ─────────────────────────────────────────────────────
    smtp_host: Optional[str] = field(default_factory=lambda: _env("SMTP_HOST"))
    smtp_port: int = field(default_factory=lambda: _int("SMTP_PORT", 587))
    smtp_username: Optional[str] = field(default_factory=lambda: _env("SMTP_USERNAME"))
    smtp_password: Optional[str] = field(default_factory=lambda: _env("SMTP_PASSWORD"))
    smtp_starttls: bool = field(default_factory=lambda: _bool("SMTP_STARTTLS", True))
    smtp_ssl: bool = field(default_factory=lambda: _bool("SMTP_SSL", False))
    mail_from: str = field(default_factory=lambda: _env("MAIL_FROM", "CareerBunker <no-reply@careerbunker.local>"))

    # ── AI providers (optional — a deterministic local engine is always available) ──
    ai_provider: str = field(default_factory=lambda: _env("AI_PROVIDER", "auto"))  # auto|openai|gemini|anthropic|local
    openai_api_key: Optional[str] = field(default_factory=lambda: _env("OPENAI_API_KEY"))
    openai_base_url: str = field(default_factory=lambda: _env("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    openai_model: str = field(default_factory=lambda: _env("OPENAI_MODEL", "gpt-4o-mini"))
    gemini_api_key: Optional[str] = field(default_factory=lambda: _env("GEMINI_API_KEY"))
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", "gemini-2.0-flash"))
    anthropic_api_key: Optional[str] = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    anthropic_model: str = field(default_factory=lambda: _env("ANTHROPIC_MODEL", "claude-3-5-haiku-latest"))
    ai_timeout_seconds: int = field(default_factory=lambda: _int("AI_TIMEOUT_SECONDS", 60))

    # ── Bootstrap admin (created at startup if no admin exists) ─────────
    bootstrap_admin_email: Optional[str] = field(default_factory=lambda: _env("BOOTSTRAP_ADMIN_EMAIL"))
    bootstrap_admin_password: Optional[str] = field(default_factory=lambda: _env("BOOTSTRAP_ADMIN_PASSWORD"))

    # ── Observability ────────────────────────────────────────────────────
    log_level: str = field(default_factory=lambda: _env("LOG_LEVEL", "INFO"))
    sentry_dsn: Optional[str] = field(default_factory=lambda: _env("SENTRY_DSN"))

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def is_test(self) -> bool:
        return self.environment == "test"

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def email_enabled(self) -> bool:
        return bool(self.smtp_host)

    def production_problems(self) -> List[str]:
        problems: List[str] = []
        if self.is_production:
            if self.secret_key.startswith("dev-insecure") or len(self.secret_key) < 32:
                problems.append("SECRET_KEY must be a random value of at least 32 characters")
            if not self.encryption_key:
                problems.append("ENCRYPTION_KEY must be set (python -m app.cli generate-keys)")
            if not self.cookie_secure:
                problems.append("COOKIE_SECURE should be true when served over HTTPS")
        return problems


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
