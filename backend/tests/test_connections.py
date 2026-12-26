"""Tests for /api/connections, secret encryption, plan limits, and shared discovery cache."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.base import APITestCase, new_client, register_user
from app.core import http
from app.db import session_scope
from app.services import discovery

FIXTURES = Path(__file__).parent / "fixtures"


class ConnectionsTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        discovery.clear_cache()

    def test_sources_catalog_and_encrypted_secrets(self) -> None:
        sources = self.client.get("/api/connections/sources")
        self.assertEqual(sources.status_code, 200)
        keys = {s["key"] for s in sources.json()["items"]}
        self.assertIn("email_alerts", keys)
        self.assertIn("email_smtp", keys)
        self.assertIn("webhook_submit", keys)

        # Channels do NOT consume the free plan's 4 discovery-connection limit (user already has 4 default public sources).
        r = self.client.put(
            "/api/connections/email_smtp",
            json={
                "enabled": True,
                "config": {"host": "smtp.example.com", "port": 587, "username": "me", "from_addr": "me@example.com"},
                "secrets": {"password": "super-secret-password"},
            },
        )
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["secrets_set"], ["password"])
        self.assertNotIn("super-secret-password", r.text)
        self.assertNotIn("secrets_encrypted", body)

        # Updating config without sending secrets preserves the stored secret.
        r2 = self.client.put(
            "/api/connections/email_smtp",
            json={"config": {"host": "smtp2.example.com", "port": 465, "ssl": True, "from_addr": "me@example.com"}},
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()["secrets_set"], ["password"])

        # Enabling a 5th discovery source on free plan hits 402 plan_limit.
        r3 = self.client.put("/api/connections/himalayas", json={"enabled": True})
        if self.user["role"] != "admin":
            self.assertEqual(r3.status_code, 402)
            self.assertEqual(r3.json()["error"]["code"], "plan_limit")
            # Disable one default source, then enable himalayas.
            self.client.put("/api/connections/arbeitnow", json={"enabled": False})
            r4 = self.client.put("/api/connections/himalayas", json={"enabled": True})
            self.assertEqual(r4.status_code, 200)
        else:
            # First test user is admin (unlimited); test plan limit on a fresh non-admin user.
            regular = new_client()
            register_user(regular)
            r_reg = regular.put("/api/connections/himalayas", json={"enabled": True})
            self.assertEqual(r_reg.status_code, 402)
            self.assertEqual(r_reg.json()["error"]["code"], "plan_limit")
            regular.put("/api/connections/arbeitnow", json={"enabled": False})
            self.assertEqual(regular.put("/api/connections/himalayas", json={"enabled": True}).status_code, 200)

        # Delete connection
        d = self.client.delete("/api/connections/email_smtp")
        self.assertEqual(d.status_code, 200)
        self.assertTrue(d.json()["ok"])

    def test_sync_enqueues_and_shared_feed_cache_avoids_duplicate_fetches(self) -> None:
        fixture_data = json.loads((FIXTURES / "remoteok.json").read_text())
        user2_client = new_client()
        u2 = register_user(user2_client)["user"]

        # Sync endpoint enqueues discovery.user task
        sync_res = self.client.post("/api/connections/remoteok/sync")
        self.assertEqual(sync_res.status_code, 200)
        self.assertIsNotNone(sync_res.json()["task_id"])

        with patch.object(http, "get_json", return_value=fixture_data) as mock_get:
            s1 = discovery.run_discovery_for_user(self.user["id"], source_key="remoteok", trigger="manual")
            s2 = discovery.run_discovery_for_user(u2["id"], source_key="remoteok", trigger="manual")

        self.assertEqual(mock_get.call_count, 1)  # shared in-memory cache hit on second user
        self.assertEqual(s1["new_jobs"], 2)
        self.assertEqual(s2["new_jobs"], 2)
        with session_scope() as db:
            runs = db.find("automation_runs", {"user_id": self.user["id"], "kind": "discovery"})
            self.assertGreaterEqual(len(runs), 1)
            self.assertEqual(runs[0]["status"], "succeeded")


if __name__ == "__main__":
    unittest.main()
