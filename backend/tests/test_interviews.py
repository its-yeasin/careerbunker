import unittest
from datetime import timedelta

from app.db import iso, session_scope, utcnow
from app.workers import queue
from tests.base import APITestCase, new_client, register_user


class InterviewsAndOffersTests(APITestCase):
    def _create_app(self, status: str = "submitted") -> str:
        r = self.client.post(
            "/api/applications",
            json={"company": "Initech", "role_title": "Backend Engineer", "status": status},
        )
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["id"]

    def test_interview_advances_stage_ics_export_and_reminder(self):
        app_id = self._create_app("submitted")
        when = iso(utcnow() + timedelta(hours=6))

        r = self.client.post(
            "/api/interviews",
            json={
                "application_id": app_id,
                "round_name": "System Design",
                "interview_type": "technical",
                "scheduled_at": when,
                "duration_minutes": 45,
                "location": "https://meet.example.com/abc",
                "interviewers": "Alice, Bob",
                "preparation_notes": "Review queues & sharding",
            },
        )
        self.assertEqual(r.status_code, 201, r.text)
        iv = r.json()
        self.assertEqual(iv["application"]["status"], "interviewing")

        # Confirm application stage moved to interviewing
        app = self.client.get(f"/api/applications/{app_id}").json()
        self.assertEqual(app["status"], "interviewing")

        # Upcoming filter
        lst = self.client.get("/api/interviews?upcoming=true").json()["items"]
        self.assertTrue(any(i["id"] == iv["id"] for i in lst))

        # ICS export
        ics_resp = self.client.get(f"/api/interviews/{iv['id']}/ics")
        self.assertEqual(ics_resp.status_code, 200)
        self.assertIn("text/calendar", ics_resp.headers.get("content-type", ""))
        text = ics_resp.text
        self.assertIn("BEGIN:VCALENDAR", text)
        self.assertIn("VERSION:2.0", text)
        self.assertIn("BEGIN:VEVENT", text)
        self.assertIn(f"UID:{iv['id']}@careerbunker", text)
        self.assertIn("SUMMARY:System Design", text)
        self.assertIn("END:VEVENT", text)
        self.assertIn("END:VCALENDAR", text)

        # Reminder background task sends once and sets reminder_sent_at
        with session_scope() as db:
            queue.enqueue(db, "reminders.interviews", {})
        queue.run_pending()
        notifs = self.client.get("/api/notifications").json()["items"]
        self.assertTrue(any(n["kind"] == "interview" and "System Design" in n["title"] for n in notifs))

        # Second run does not duplicate reminder
        before = len(notifs)
        with session_scope() as db:
            queue.enqueue(db, "reminders.interviews", {})
        queue.run_pending()
        after = len(self.client.get("/api/notifications").json()["items"])
        self.assertEqual(after, before)

        # Update & delete
        upd = self.client.put(f"/api/interviews/{iv['id']}", json={"outcome": "passed", "feedback": "Strong"})
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.json()["outcome"], "passed")

        other = new_client()
        register_user(other)
        self.assertEqual(other.get(f"/api/interviews/{iv['id']}/ics").status_code, 404)
        self.assertEqual(other.put(f"/api/interviews/{iv['id']}", json={"outcome": "failed"}).status_code, 404)
        self.assertEqual(other.delete(f"/api/interviews/{iv['id']}").status_code, 404)

        self.assertEqual(self.client.delete(f"/api/interviews/{iv['id']}").status_code, 200)

    def test_offers_lifecycle_and_isolation(self):
        app_id = self._create_app("submitted")
        r = self.client.post(
            "/api/offers",
            json={"application_id": app_id, "base_salary": 180000, "currency": "USD", "equity": "0.1%"},
        )
        self.assertEqual(r.status_code, 201, r.text)
        offer = r.json()
        self.assertEqual(offer["application"]["status"], "offer")

        listed = self.client.get("/api/offers").json()["items"]
        self.assertEqual(len(listed), 1)

        upd = self.client.put(f"/api/offers/{offer['id']}", json={"status": "accepted"})
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(self.client.get(f"/api/applications/{app_id}").json()["status"], "accepted")

        other = new_client()
        register_user(other)
        self.assertEqual(other.put(f"/api/offers/{offer['id']}", json={"status": "declined"}).status_code, 404)
        self.assertEqual(other.delete(f"/api/offers/{offer['id']}").status_code, 404)

        self.assertEqual(self.client.delete(f"/api/offers/{offer['id']}").status_code, 200)


if __name__ == "__main__":
    unittest.main()
