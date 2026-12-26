"""Structured logging setup."""
from __future__ import annotations

import logging
import sys

from app.core.config import settings


def configure_logging() -> None:
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    fmt = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    logging.basicConfig(level=level, format=fmt, stream=sys.stdout, force=True)
    for noisy in ("httpx", "httpcore", "urllib3", "botocore", "apscheduler.executors.default"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if settings.sentry_dsn:
        try:
            import sentry_sdk

            sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.environment, traces_sample_rate=0.05)
        except Exception:  # pragma: no cover
            logging.getLogger(__name__).warning("Sentry init failed")
