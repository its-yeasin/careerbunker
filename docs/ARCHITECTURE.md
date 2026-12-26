# Architecture

```mermaid
flowchart LR
  subgraph Client
    SPA["Web app (ES modules)"]
  end
  subgraph Edge
    Proxy["Caddy / nginx (TLS)"]
  end
  subgraph App
    API["FastAPI API"]
    Worker["Worker pool"]
    Sched["Scheduler (leader-elected)"]
  end
  DB[("PostgreSQL / SQLite")]
  Store[("Local disk / S3")]
  Sources["Job sources: public APIs, ATS boards, feeds, career pages, IMAP alerts"]
  AI["LLM provider (optional)"]
  Mail["SMTP / webhooks"]

  SPA --> Proxy --> API
  API --> DB
  API --> Store
  Sched -->|enqueue| DB
  Worker -->|claim tasks| DB
  Worker --> Sources
  Worker --> AI
  Worker --> Mail
  API --> AI
```

## Components

| Component | Location | Notes |
| --- | --- | --- |
| API | `backend/app/main.py`, `app/api/routes/*` | Routers auto-discovered; consistent error envelope; security headers; request IDs; OpenAPI at `/api/docs` |
| Auth | `app/api/routes/auth.py`, `app/core/security.py` | scrypt password hashing, 15-min HS256 access tokens held in memory, rotating httpOnly refresh cookie sessions (revocable), email verification, password reset, token-version revocation |
| Data | `app/db/*` | Declarative schema → DDL for SQLite (WAL) and PostgreSQL; versioned migrations with cross-process locking; every tenant row carries `user_id` |
| Task queue | `app/workers/queue.py` | Durable `tasks` table, `FOR UPDATE SKIP LOCKED` on PostgreSQL, retries with exponential backoff, dedupe keys, dead-lettering |
| Workers | `app/workers/runner.py` | Thread pool consuming tasks, heartbeats, graceful shutdown; scale horizontally by adding processes/containers |
| Scheduler | `app/workers/runner.py` | Leader election through the `locks` table so only one instance schedules discovery, digests, reminders and maintenance |
| Integrations | `app/integrations/` | One adapter per source with config schema, compliance notes and normalization into a common job model; dedupe by source id and cross-source fingerprint |
| Matching | `app/services/matching.py` | Deterministic explainable scoring + optional AI refinement grounded in verified facts |
| Applications | `app/services/applications.py`, `submitters.py` | Preparation, verification gate, approval workflow, handoff/email/webhook submission |
| Documents | `app/services/resume_*.py`, `cover_letters.py` | Resume parsing (PDF/DOCX/TXT), ATS-safe PDF & DOCX rendering without third-party libraries |
| Notifications | `app/services/notifications.py`, `digest.py` | In-app, email, webhook; digests; reminders |
| Storage | `app/services/storage.py` | Local filesystem or any S3-compatible bucket (SigV4) |
| Frontend | `frontend/` | Dependency-free SPA: router, view lifecycle, design system; served by the API or any static host |

## Scaling path

1. **Single box** – SQLite + `EMBEDDED_WORKER=true` (`./scripts/run.sh`).
2. **Small team** – Docker Compose: PostgreSQL, API ×N, worker ×N, one scheduler (more are safe; leader lock).
3. **SaaS scale** – managed PostgreSQL, S3 storage, API behind a load balancer, autoscaled worker pool.
   Shared public feeds are fetched once per window and fanned out to users, so provider load stays
   constant as users grow.

Plans (`app/services/plans.py`) define per-tenant limits (resumes, AI generations/day, connections,
applications/day, minimum discovery interval) enforced server-side with `usage_counters`, ready for a
billing provider to set `users.plan`.

## Design decisions

* **Lean dependency surface** – only FastAPI/pydantic/uvicorn/cryptography (+ psycopg for PostgreSQL).
  HTTP client, JWT, PDF/DOCX writers, resume parser, sanitizer and queue are in-house, which keeps the
  supply chain small and the image tiny.
* **Verified-facts boundary** – AI and automation only ever read *verified* profile facts and answers.
* **Compliance by construction** – sources that forbid automation are integrated only through
  official alert emails or user-supplied links; there is no code path that scrapes them or submits to them.
