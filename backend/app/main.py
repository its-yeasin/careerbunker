"""CareerBunker API application factory."""
from __future__ import annotations

import importlib
import logging
import pkgutil
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response

from app.core.config import settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging

log = logging.getLogger("careerbunker")


def _discover_routers() -> APIRouter:
    """Include every ``router`` defined in ``app.api.routes.*`` modules."""
    import app.api.routes as routes_pkg

    api = APIRouter(prefix="/api")
    for mod in sorted(pkgutil.iter_modules(routes_pkg.__path__), key=lambda m: m.name):
        module = importlib.import_module(f"app.api.routes.{mod.name}")
        router = getattr(module, "router", None)
        if router is not None:
            api.include_router(router)
    return api


def _load_task_handlers() -> None:
    """Import modules that register background task handlers."""
    try:
        importlib.import_module("app.workers.tasks")
    except ModuleNotFoundError as exc:
        if exc.name != "app.workers.tasks":
            raise
    importlib.import_module("app.services.notifications")


def bootstrap() -> None:
    """Run migrations and create the bootstrap admin (idempotent)."""
    from app.db import get_database, session_scope
    from app.db.migrations import migrate

    migrate(get_database())
    if settings.bootstrap_admin_email and settings.bootstrap_admin_password:
        from app.core.security import hash_password
        from app.services.accounts import provision_user

        with session_scope() as db:
            email = settings.bootstrap_admin_email.strip().lower()
            user = db.find_one("users", {"email": email})
            if not user:
                user = db.insert(
                    "users",
                    {"email": email, "password_hash": hash_password(settings.bootstrap_admin_password), "full_name": "Administrator", "role": "admin"},
                )
                provision_user(db, user)
                log.info("Bootstrap admin %s created", email)
            elif user["role"] != "admin":
                db.update("users", user["id"], {"role": "admin"})


def create_app() -> FastAPI:
    configure_logging()
    for problem in settings.production_problems():
        log.warning("CONFIG: %s", problem)

    app = FastAPI(
        title="CareerBunker API",
        version=settings.version,
        description="CareerBunker — Your Career Command Center. Autonomous job discovery & application management.",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=_lifespan,
    )
    register_error_handlers(app)

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def _request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        start = time.perf_counter()
        try:
            response: Response = await call_next(request)
        except Exception:  # noqa: BLE001
            log.exception("Unhandled error on %s %s [%s]", request.method, request.url.path, request_id)
            response = JSONResponse(status_code=500, content={"error": {"code": "internal_error", "message": "Something went wrong on our side. The error has been logged."}})
        elapsed = (time.perf_counter() - start) * 1000
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if settings.cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
            if elapsed > 1500:
                log.warning("Slow request %s %s took %.0fms", request.method, request.url.path, elapsed)
        return response

    @app.get("/api/health", tags=["system"])
    def health():
        from app.db import session_scope

        db_ok = True
        try:
            with session_scope() as db:
                db.scalar("SELECT 1")
        except Exception:  # noqa: BLE001
            db_ok = False
        return JSONResponse(
            status_code=200 if db_ok else 503,
            content={"status": "ok" if db_ok else "degraded", "database": db_ok, "version": settings.version, "app": settings.app_name},
        )

    app.include_router(_discover_routers())
    _load_task_handlers()

    if settings.serve_frontend:
        _mount_frontend(app)

    return app


@asynccontextmanager
async def _lifespan(app: FastAPI):
    import os

    if os.environ.get("AUTO_MIGRATE", "true").lower() != "false":
        bootstrap()
    stop_event = None
    if settings.embedded_worker:
        from app.workers import runner

        stop_event = getattr(runner, "STOP", None)
        t = threading.Thread(target=runner.run_forever, kwargs={"with_scheduler": True}, name="cb-embedded-worker", daemon=True)
        t.start()
        log.info("Embedded worker + scheduler started")
    yield
    if stop_event is not None:
        stop_event.set()


def _mount_frontend(app: FastAPI) -> None:
    """Serve the SPA (single-container deployments). In production nginx can serve it instead."""
    root = Path(settings.frontend_dir).resolve()
    if not (root / "index.html").is_file():
        log.info("Frontend directory %s not found — API-only mode", root)
        return
    index = root / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"error": {"code": "not_found", "message": "Not found"}})
        candidate = (root / full_path).resolve()
        if full_path and root in candidate.parents and candidate.is_file():
            long_lived = full_path.endswith((".woff2", ".png", ".jpg", ".ico"))
            headers = {"Cache-Control": "public, max-age=604800" if long_lived else "no-cache"}
            return FileResponse(candidate, headers=headers)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


app = create_app()
