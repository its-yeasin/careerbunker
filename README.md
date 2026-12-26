# CareerBunker

**Your Career Command Center.**

CareerBunker is a self-hostable, multi-tenant SaaS that runs your job search around the clock: it
discovers openings from compliant sources, scores every role against your verified profile, prepares
tailored application packets, routes them through your approval, and tracks everything through
interviews and offers.

> CareerBunker never submits fabricated or unverified information. Imported and AI-drafted content stays
> *unverified* until you confirm it, and automated submission is only possible through channels you
> authorize (your own email or webhook). See [docs/COMPLIANCE.md](docs/COMPLIANCE.md).

## Features

| Area | What it does |
| --- | --- |
| Job discovery | Remote OK, We Work Remotely, Remotive, Arbeitnow, Himalayas, Jobicy, Greenhouse, Lever, Ashby, SmartRecruiters, Workable, company career pages (schema.org JobPosting), RSS/Atom, LinkedIn/Indeed/Wellfound/Glassdoor alert emails (IMAP), manual URL import |
| AI matching | Deterministic weighted scorer (skills, title, seniority, location, salary, recency, keywords) plus optional LLM refinement (OpenAI-compatible, Gemini, Anthropic) |
| Candidate profile | Personal details, experience, education, skills, projects, certifications, salary, availability, work authorization; per-fact verification |
| Resume importer | PDF / DOCX / TXT parsing into a reviewable, unverified profile draft |
| Resume builder | Multiple ATS-friendly resumes, three templates, job tailoring, ATS check, PDF/DOCX/TXT/MD/JSON export |
| Cover letters | Job-specific generation (local engine or AI), templates with placeholders, approval, export |
| Answer library | Common & platform-specific application questions with verification and AI drafting |
| Application automation | Queue with verification gate, manual-approval and authorized auto-apply modes, handoff packets, email & webhook submitters, daily caps |
| Job management | Save, shortlist, label, categorize, prioritize, bulk actions |
| Tracking | Kanban pipeline, interviews (ICS export) and offers |
| Notifications | In-app, email and Slack/Discord-compatible webhooks; daily digest; interview reminders |
| 24/7 automation | Durable DB-backed task queue, worker pool, leader-elected scheduler |
| Activity logs | Every automation run, decision, error and application event |
| Admin | Users, plans, roles, task queue, runs, source health, global settings, maintenance |

## Quick start (local)

Requirements: Python 3.11+.

```bash
pip install -r backend/requirements.txt   # fastapi, uvicorn, pydantic, python-multipart, cryptography
./scripts/run.sh                          # API + web app + embedded worker on http://localhost:8000
```

The first account you register becomes the administrator. Then upload your resume on the onboarding
screen to seed your profile.

Run the tests:

```bash
make test
```

## Production

```bash
cp .env.example .env            # set DOMAIN, SECRET_KEY, ENCRYPTION_KEY, SMTP, AI keys…
cd backend && python3 -m app.cli generate-keys && cd ..
docker compose up -d --build    # PostgreSQL + API + worker + scheduler + Caddy (automatic HTTPS)
```

Systemd, nginx and PM2 alternatives are in [`deploy/`](deploy). Full guide: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Documentation

* [Architecture](docs/ARCHITECTURE.md)
* [API contract](docs/API.md) — interactive docs at `/api/docs`
* [Deployment](docs/DEPLOYMENT.md)
* [Compliance & data integrity](docs/COMPLIANCE.md)

## Repository layout

```
backend/            FastAPI application, workers, integrations, tests
  app/api/routes/   REST endpoints (auto-registered)
  app/services/     domain logic (matching, applications, documents, notifications…)
  app/integrations/ job source adapters
  app/workers/      task queue, worker pool, scheduler
  app/db/           schema, migrations, SQLite/PostgreSQL access layer
frontend/           dependency-free ES-module web app (no build step)
deploy/             Caddy, nginx, systemd, PM2
docs/               architecture, API, deployment, compliance
```

## License

Proprietary — © CareerBunker. All rights reserved.
