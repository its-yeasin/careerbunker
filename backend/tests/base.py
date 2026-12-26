"""Shared test bootstrap: isolated temp SQLite DB + storage, test environment."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="careerbunker-test-")
os.environ["ENVIRONMENT"] = "test"
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_TMP}/test.db"
os.environ["STORAGE_LOCAL_PATH"] = f"{_TMP}/storage"
os.environ["SERVE_FRONTEND"] = "false"
os.environ["AI_PROVIDER"] = "local"
os.environ["CAREERBUNKER_ENV_FILE"] = "/nonexistent"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import bootstrap, create_app  # noqa: E402
from tests.asgi_client import ASGITestClient  # noqa: E402

bootstrap()
APP = create_app()

STRONG_PASSWORD = "Bunker-Pass-2026!"
_counter = {"n": 0}


def new_client() -> ASGITestClient:
    return ASGITestClient(APP)


def register_user(client: ASGITestClient, email: str | None = None, full_name: str = "Test Operator") -> dict:
    _counter["n"] += 1
    email = email or f"user{_counter['n']}-{os.getpid()}@example.com"
    resp = client.post("/api/auth/register", json={"email": email, "password": STRONG_PASSWORD, "full_name": full_name})
    assert resp.status_code == 201, resp.text
    data = resp.json()
    client.token = data["access_token"]
    return data


class APITestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.client = new_client()
        self.auth = register_user(self.client)
        self.user = self.auth["user"]
