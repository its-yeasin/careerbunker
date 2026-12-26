import unittest

from app.services import answers as answers_svc
from tests.base import APITestCase, new_client, register_user


class AnswersTests(APITestCase):
    def test_crud_verification_rules_and_isolation(self):
        # Seeded entries exist and are unverified
        lst = self.client.get("/api/answers")
        self.assertEqual(lst.status_code, 200, lst.text)
        self.assertGreaterEqual(len(lst.json()["items"]), 10)
        self.assertIn("eligibility", lst.json()["categories"])

        # Manual create with non-empty answer defaults verified=True
        c = self.client.post(
            "/api/answers",
            json={
                "question": "Do you have experience with GraphQL?",
                "answer": "Yes, 2 years in production.",
                "category": "technical",
            },
        )
        self.assertEqual(c.status_code, 201, c.text)
        aid = c.json()["id"]
        self.assertTrue(c.json()["verified"])

        # Updating answer WITHOUT explicit verified clears verified=False
        up = self.client.put(f"/api/answers/{aid}", json={"answer": "Yes, 3 years in production."})
        self.assertEqual(up.status_code, 200)
        self.assertFalse(up.json()["verified"])

        # Re-verify explicitly
        vr = self.client.post(f"/api/answers/{aid}/verify", json={"verified": True})
        self.assertEqual(vr.status_code, 200)
        self.assertTrue(vr.json()["verified"])

        # Updating answer WITH explicit verified=True keeps it verified
        up2 = self.client.put(f"/api/answers/{aid}", json={"answer": "Yes, 4 years.", "verified": True})
        self.assertEqual(up2.status_code, 200)
        self.assertTrue(up2.json()["verified"])

        # Filtering
        flt = self.client.get("/api/answers", params={"verified": "true", "q": "GraphQL"})
        self.assertEqual(len(flt.json()["items"]), 1)

        # Cross-tenant isolation
        other = new_client()
        register_user(other)
        self.assertEqual(other.put(f"/api/answers/{aid}", json={"answer": "Nope"}).status_code, 404)
        self.assertEqual(other.post(f"/api/answers/{aid}/verify", json={"verified": False}).status_code, 404)
        self.assertEqual(other.delete(f"/api/answers/{aid}").status_code, 404)

    def test_match_synonyms_and_platform_preference(self):
        self.client.post(
            "/api/answers",
            json={
                "question": "Will you require visa sponsorship?",
                "answer": "No",
                "platform": "",
                "category": "eligibility",
                "verified": True,
            },
        )
        gh = self.client.post(
            "/api/answers",
            json={
                "question": "Will you require visa sponsorship?",
                "answer": "No — US citizen",
                "platform": "greenhouse",
                "category": "eligibility",
                "verified": True,
            },
        ).json()

        r = self.client.post(
            "/api/answers/match",
            json={
                "questions": [
                    "Do you need immigration sponsorship now or in the future?",
                    "Completely unrelated favorite color question?",
                ],
                "platform": "greenhouse",
            },
        )
        self.assertEqual(r.status_code, 200, r.text)
        items = r.json()["items"]
        self.assertEqual(len(items), 2)
        self.assertIsNotNone(items[0]["match"])
        self.assertEqual(items[0]["match"]["id"], gh["id"])
        self.assertGreaterEqual(items[0]["confidence"], 0.8)
        self.assertIsNone(items[1]["match"])
        self.assertEqual(items[1]["confidence"], 0.0)

    def test_answer_for_profile_field_mapping(self):
        full = {
            "profile": {
                "full_name": "Sara Khan",
                "email": "sara@example.com",
                "phone": "+1 555 0199",
                "location": "London, UK",
                "linkedin_url": "https://linkedin.com/in/sara",
                "github_url": "https://github.com/sara",
                "portfolio_url": "https://sara.dev",
                "years_experience": 7.0,
                "salary_expectation_min": 120000,
                "salary_expectation_max": 145000,
                "salary_currency": "USD",
                "salary_period": "year",
                "notice_period_days": 30,
                "earliest_start_date": "2027-02-01",
                "work_authorization": [{"country": "UK", "status": "Authorized"}],
                "requires_sponsorship": False,
                "willing_to_relocate": True,
                "verified_fields": {"email": True, "requires_sponsorship": True},
            }
        }
        val, ver, fld = answers_svc.answer_for_profile_field(full, "What is your email address?")
        self.assertEqual((val, ver, fld), ("sara@example.com", True, "email"))
        self.assertEqual(answers_svc.answer_for_profile_field(full, "LinkedIn URL")[0], "https://linkedin.com/in/sara")
        self.assertEqual(answers_svc.answer_for_profile_field(full, "GitHub profile")[0], "https://github.com/sara")
        self.assertEqual(answers_svc.answer_for_profile_field(full, "Portfolio URL")[0], "https://sara.dev")
        self.assertEqual(answers_svc.answer_for_profile_field(full, "Years of experience")[0], "7")
        self.assertIn("120,000", answers_svc.answer_for_profile_field(full, "Expected salary")[0] or "")
        self.assertEqual(answers_svc.answer_for_profile_field(full, "Notice period")[0], "30 days")
        self.assertEqual(answers_svc.answer_for_profile_field(full, "Earliest start date")[0], "2027-02-01")
        self.assertIn("UK", answers_svc.answer_for_profile_field(full, "Are you authorized to work?")[0] or "")
        self.assertEqual(answers_svc.answer_for_profile_field(full, "Do you need visa sponsorship?"), ("No", True, "requires_sponsorship"))
        self.assertEqual(answers_svc.answer_for_profile_field(full, "Are you willing to relocate?")[0], "Yes")

    def test_draft_uses_only_verified_facts_and_is_never_verified(self):
        # Put an unverified phone number -> must NOT be drafted!
        self.client.put("/api/profile", json={"phone": "+1 999 000 1111", "_keep_unverified": True})
        self.client.post("/api/profile/skills", json={"name": "VerifiedPython", "verified": True})
        self.client.post("/api/profile/skills", json={"name": "UnverifiedGo", "verified": False})

        d_sens = self.client.post("/api/answers/draft", json={"question": "Do you require visa sponsorship?"})
        self.assertEqual(d_sens.status_code, 200)
        self.assertFalse(d_sens.json()["verified"])
        self.assertIn("ADD DETAIL", d_sens.json()["answer"])

        d_skill = self.client.post("/api/answers/draft", json={"question": "What is your greatest strength?"})
        self.assertEqual(d_skill.status_code, 200)
        self.assertFalse(d_skill.json()["verified"])
        self.assertIn("VerifiedPython", d_skill.json()["answer"])
        self.assertNotIn("UnverifiedGo", d_skill.json()["answer"])


if __name__ == "__main__":
    unittest.main()
