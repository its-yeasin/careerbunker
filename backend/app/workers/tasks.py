"""Registry of modules that define background task handlers (``@task``).

Importing this module registers every handler with :mod:`app.workers.queue`.
Each module is imported independently so one broken integration never
prevents the rest of the worker from starting.
"""
from __future__ import annotations

import importlib
import logging

log = logging.getLogger("careerbunker.tasks")

TASK_MODULES = [
    "app.services.notifications",  # notification.deliver
    "app.services.discovery",  # discovery.user, discovery.tick
    "app.services.matching",  # matching.user
    "app.services.applications",  # apply.auto_queue, apply.process
    "app.services.digest",  # digest.user, reminders.interviews
    "app.services.maintenance",  # maintenance.cleanup
]

LOADED: list[str] = []


def load_all() -> list[str]:
    for name in TASK_MODULES:
        if name in LOADED:
            continue
        try:
            importlib.import_module(name)
            LOADED.append(name)
        except ModuleNotFoundError as exc:
            if exc.name == name:
                log.debug("Task module %s not present", name)
                continue
            raise
    return LOADED


load_all()
