# Compliance & data integrity

CareerBunker automates the tedious parts of a job search **without** breaking platform rules or
misrepresenting the candidate.

## 1. Verified-only submissions

* Everything imported from a resume, parsed from an email or drafted by AI is stored as **unverified**.
* Only an explicit user action (editing a field, pressing *Verify*) marks a fact verified.
* AI generation (cover letters, answer drafts, tailored summaries) receives **only verified facts** and
  is instructed never to invent employers, titles, dates, credentials, skills or metrics.
* The **verification gate** runs before every submission and blocks it when any of these are true:
  a required answer is missing or unverified · a required profile field (name, email, phone, location,
  work authorization) is unverified · no resume is attached · the cover letter needs review ·
  the match score is below the configured threshold · the daily cap (user setting and plan) is reached ·
  the submission channel cannot be automated.

## 2. Apply modes

| Mode | Behaviour |
| --- | --- |
| Off | Discovery and matching only |
| Manual | You create applications yourself; nothing is queued automatically |
| Approval (default) | High matches are prepared and queued; each one waits for your approval |
| Auto | Requires explicit acknowledgement. Only applications with **zero** gate issues, score ≥ auto-apply threshold, under the daily cap, and with an authorized automated channel (your own SMTP mailbox or your own webhook) are submitted automatically. Everything else falls back to approval. |

Admins can disable auto-apply globally (`/admin/settings`).

## 3. Platform policies

| Platform | Integration | Why |
| --- | --- | --- |
| LinkedIn | Job-alert emails from your own mailbox (IMAP) + links you import | LinkedIn's User Agreement prohibits scraping and automated activity. CareerBunker never fetches LinkedIn pages or automates Easy Apply. |
| Indeed | Job-alert emails + imported links | Indeed's terms prohibit scraping/automated applying. |
| Wellfound | Job-alert emails + imported links | No public API for third parties. |
| Glassdoor / ZipRecruiter | Job-alert emails | Same as above. |
| Remote OK | Public API (attribution link kept on every job) | Allowed by Remote OK API terms. |
| We Work Remotely | Public RSS feeds | Published for syndication. |
| Remotive, Arbeitnow, Himalayas, Jobicy | Public job APIs | Documented public APIs, polite polling. |
| Greenhouse, Lever, Ashby, SmartRecruiters, Workable | Public job-board APIs for the companies you choose | Documented public posting APIs. |
| Company career pages | schema.org `JobPosting` structured data | robots.txt is honoured; pages that disallow crawling are skipped. |

Applications to any employer are completed via a **handoff packet** (copy-ready answers, resume and
cover letter, the employer's apply link) unless you configured your own email or webhook channel.

All outbound requests identify themselves with a descriptive User-Agent, respect `robots.txt` where
applicable, are rate-limited and cached, and public feeds are fetched once per window for all users.

## 4. Data protection

* Passwords hashed with scrypt; refresh sessions revocable; access tokens short-lived.
* Third-party credentials (IMAP, SMTP, webhook secrets) encrypted at rest with Fernet (`ENCRYPTION_KEY`)
  and never returned by the API.
* Users can export all of their data (`GET /api/auth/export`) and permanently delete their account.
* Activity logs record every automated decision for auditability.
