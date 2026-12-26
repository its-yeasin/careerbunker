import unittest

from tests.base import STRONG_PASSWORD, APITestCase, new_client, register_user


class AuthTests(unittest.TestCase):
    def test_register_login_refresh_logout(self):
        c = new_client()
        data = register_user(c, "auth-flow@example.com")
        self.assertIn("access_token", data)
        self.assertIn("cb_refresh", c.cookies)
        me = c.get("/api/auth/me")
        self.assertEqual(me.status_code, 200, me.text)
        self.assertEqual(me.json()["email"], "auth-flow@example.com")

        old_refresh = c.cookies["cb_refresh"]
        r = c.post("/api/auth/refresh")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotEqual(c.cookies["cb_refresh"], old_refresh, "refresh token must rotate")

        c.post("/api/auth/logout")
        self.assertNotIn("cb_refresh", c.cookies)
        c2 = new_client()
        bad = c2.post("/api/auth/login", json={"email": "auth-flow@example.com", "password": "wrong-password-1A"})
        self.assertEqual(bad.status_code, 401)
        ok = c2.post("/api/auth/login", json={"email": "auth-flow@example.com", "password": STRONG_PASSWORD})
        self.assertEqual(ok.status_code, 200, ok.text)

    def test_duplicate_and_weak(self):
        c = new_client()
        register_user(c, "dupe@example.com")
        r = c.post("/api/auth/register", json={"email": "dupe@example.com", "password": STRONG_PASSWORD})
        self.assertEqual(r.status_code, 409)
        r = c.post("/api/auth/register", json={"email": "weak@example.com", "password": "short"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"]["code"], "weak_password")

    def test_unauthenticated(self):
        c = new_client()
        self.assertEqual(c.get("/api/auth/me").status_code, 401)

    def test_change_password_revokes_old_tokens(self):
        c = new_client()
        register_user(c, "rotate@example.com")
        old = c.token
        r = c.post("/api/auth/change-password", json={"current_password": STRONG_PASSWORD, "new_password": "Another-Pass-2027!"})
        self.assertEqual(r.status_code, 200, r.text)
        c.token = old
        self.assertEqual(c.get("/api/auth/me").status_code, 401)

    def test_reset_password_flow(self):
        from app.services import mailer

        c = new_client()
        register_user(c, "reset@example.com")
        mailer.OUTBOX.clear()
        c.post("/api/auth/forgot-password", json={"email": "reset@example.com"})
        self.assertTrue(mailer.OUTBOX)
        body = mailer.OUTBOX[-1].get_body(("plain",)).get_content()
        token = body.split("token=")[1].split()[0]
        r = c.post("/api/auth/reset-password", json={"token": token, "password": "Fresh-Pass-2028!"})
        self.assertEqual(r.status_code, 200, r.text)
        r = c.post("/api/auth/reset-password", json={"token": token, "password": "Fresh-Pass-2029!"})
        self.assertEqual(r.status_code, 400)


class ProvisioningTests(APITestCase):
    def test_export_contains_seeded_rows(self):
        r = self.client.get("/api/auth/export")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(len(data["candidate_profiles"]), 1)
        self.assertTrue(len(data["answer_entries"]) >= 10)
        self.assertTrue(all(not a["verified"] and a["answer"] == "" for a in data["answer_entries"]))


if __name__ == "__main__":
    unittest.main()
