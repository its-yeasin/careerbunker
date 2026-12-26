"""CareerBunker command-line interface.

Usage:
    python3 -m app.cli migrate
    python3 -m app.cli worker
    python3 -m app.cli scheduler
    python3 -m app.cli run-all
    python3 -m app.cli create-admin --email admin@example.com --password '...'
    python3 -m app.cli generate-keys
    python3 -m app.cli run-task <kind> [json_payload]
    python3 -m app.cli seed-demo-jobs [--email user@example.com]
"""
from __future__ import annotations

import argparse
import json
import secrets
import sys
from datetime import timedelta
from typing import List, Optional

from app.core import crypto
from app.core.security import hash_password
from app.db import get_database, iso, session_scope, utcnow
from app.db.migrations import migrate
from app.integrations.base import NormalizedJob
from app.services import jobs as jobs_svc, matching, profile as profile_svc
from app.services.accounts import provision_user
from app.workers import queue, runner, tasks


def _demo_jobs() -> List[tuple[str, NormalizedJob]]:
    now = utcnow()

    def ago(hours: int) -> str:
        return iso(now - timedelta(hours=hours)) or ""

    return [
        (
            "greenhouse",
            NormalizedJob(
                external_id="demo-gh-stripe-1",
                title="Senior Full Stack Engineer",
                company="Stripe",
                url="https://boards.greenhouse.io/stripe/jobs/900101",
                apply_url="https://boards.greenhouse.io/stripe/jobs/900101",
                apply_method="ats",
                location="Remote — US / Canada",
                remote_type="remote",
                employment_type="full_time",
                seniority="senior",
                salary_min=185000,
                salary_max=235000,
                salary_currency="USD",
                tags=["Python", "TypeScript", "React", "PostgreSQL", "Payments"],
                posted_at=ago(6),
                description=(
                    "Build high-reliability developer dashboards and billing APIs used by millions of businesses. "
                    "Stack: Python, TypeScript, React, Next.js, PostgreSQL, Redis, Docker, and AWS. "
                    "Strong experience with REST APIs, distributed systems, automated testing, and CI/CD expected."
                ),
            ),
        ),
        (
            "remoteok",
            NormalizedJob(
                external_id="demo-rok-1",
                title="Senior Python Backend Engineer",
                company="Northstar Cloud",
                url="https://remoteok.com/remote-jobs/demo-python-backend",
                apply_url="https://remoteok.com/remote-jobs/demo-python-backend",
                apply_method="external",
                location="Remote (Worldwide)",
                remote_type="remote",
                employment_type="full_time",
                seniority="senior",
                salary_min=150000,
                salary_max=190000,
                salary_currency="USD",
                tags=["Python", "FastAPI", "PostgreSQL", "Kubernetes", "AWS"],
                posted_at=ago(10),
                description=(
                    "Design multi-tenant APIs and durable background workers using Python, FastAPI, PostgreSQL, Redis, "
                    "Docker, Kubernetes, and AWS. Experience with observability (Prometheus, Grafana) and security is a plus."
                ),
            ),
        ),
        (
            "weworkremotely",
            NormalizedJob(
                external_id="demo-wwr-1",
                title="Staff Frontend Engineer (React & TypeScript)",
                company="RelayLabs",
                url="https://weworkremotely.com/remote-jobs/demo-relaylabs-frontend",
                apply_url="https://weworkremotely.com/remote-jobs/demo-relaylabs-frontend",
                apply_method="external",
                location="Remote — Global",
                remote_type="remote",
                employment_type="full_time",
                seniority="staff",
                salary_min=170000,
                salary_max=210000,
                salary_currency="USD",
                tags=["React", "TypeScript", "Next.js", "Tailwind CSS", "Frontend"],
                posted_at=ago(18),
                description=(
                    "Lead frontend architecture for our real-time collaboration workspace. "
                    "Deep expertise in React, TypeScript, Next.js, Tailwind CSS, accessibility, and performance optimization required."
                ),
            ),
        ),
        (
            "remotive",
            NormalizedJob(
                external_id="demo-rem-1",
                title="Full Stack Software Engineer",
                company="Fieldwork HQ",
                url="https://remotive.com/remote-jobs/software-dev/demo-fieldwork",
                apply_url="https://remotive.com/remote-jobs/software-dev/demo-fieldwork",
                apply_method="external",
                location="Remote — Europe / Americas",
                remote_type="remote",
                employment_type="full_time",
                seniority="mid",
                salary_min=115000,
                salary_max=145000,
                salary_currency="USD",
                tags=["Node.js", "React", "TypeScript", "PostgreSQL", "SaaS"],
                posted_at=ago(26),
                description=(
                    "Ship customer-facing SaaS workflows end-to-end across Node.js, Express, React, TypeScript, PostgreSQL, "
                    "and Docker. Comfort owning features from design review through deployment."
                ),
            ),
        ),
        (
            "arbeitnow",
            NormalizedJob(
                external_id="demo-arb-1",
                title="Platform & DevOps Engineer",
                company="AlpenGrid GmbH",
                url="https://www.arbeitnow.com/jobs/demo-alpengrid-devops",
                apply_url="https://www.arbeitnow.com/jobs/demo-alpengrid-devops",
                apply_method="external",
                location="Berlin, Germany (Hybrid)",
                remote_type="hybrid",
                employment_type="full_time",
                seniority="senior",
                salary_min=85000,
                salary_max=105000,
                salary_currency="EUR",
                tags=["Kubernetes", "Terraform", "AWS", "CI/CD", "Linux"],
                posted_at=ago(34),
                description=(
                    "Scale energy-grid telemetry infrastructure on AWS with Terraform, Kubernetes, Helm, GitHub Actions, "
                    "Linux, Prometheus, and Grafana. Visa sponsorship available for Berlin relocation."
                ),
            ),
        ),
        (
            "lever",
            NormalizedJob(
                external_id="demo-lev-1",
                title="Senior Product Manager — Developer Tools",
                company="VectorBuild",
                url="https://jobs.lever.co/vectorbuild/demo-pm-devtools",
                apply_url="https://jobs.lever.co/vectorbuild/demo-pm-devtools/apply",
                apply_method="ats",
                location="Remote — US",
                remote_type="remote",
                employment_type="full_time",
                seniority="senior",
                salary_min=160000,
                salary_max=200000,
                salary_currency="USD",
                tags=["Product Management", "SaaS", "API Design", "Analytics"],
                posted_at=ago(42),
                description=(
                    "Own the roadmap for our CLI, SDKs, and API platform. Partner closely with engineering and design, "
                    "run customer discovery, define KPIs, and drive B2B SaaS growth."
                ),
            ),
        ),
        (
            "remoteok",
            NormalizedJob(
                external_id="demo-rok-email-1",
                title="Founding Software Engineer (Apply by Email)",
                company="Harborlight Systems",
                url="https://harborlight.example/careers/founding-engineer",
                apply_url="",
                apply_email="hiring@harborlight.example",
                apply_method="email",
                location="Remote (Worldwide)",
                remote_type="remote",
                employment_type="full_time",
                seniority="senior",
                salary_min=145000,
                salary_max=185000,
                salary_currency="USD",
                tags=["Python", "React", "TypeScript", "SQLite", "FastAPI"],
                posted_at=ago(12),
                description=(
                    "Join a 4-person team building privacy-first workflow software. Work across Python, FastAPI, React, "
                    "TypeScript, and PostgreSQL. Email your resume and cover note directly to hiring@harborlight.example."
                ),
            ),
        ),
        (
            "remotive",
            NormalizedJob(
                external_id="demo-rem-email-2",
                title="Backend Engineer — Data Pipelines (Email Apply)",
                company="SignalMesh",
                url="https://signalmesh.example/jobs/backend-data",
                apply_url="",
                apply_email="careers@signalmesh.example",
                apply_method="email",
                location="Remote — EU / UK / US East",
                remote_type="remote",
                employment_type="full_time",
                seniority="mid",
                salary_min=120000,
                salary_max=150000,
                salary_currency="USD",
                tags=["Python", "Kafka", "PostgreSQL", "Airflow", "Data Engineering"],
                posted_at=ago(20),
                description=(
                    "Build streaming ETL pipelines using Python, Apache Kafka, Airflow, PostgreSQL, and Snowflake. "
                    "Applications accepted directly via email at careers@signalmesh.example."
                ),
            ),
        ),
        (
            "greenhouse",
            NormalizedJob(
                external_id="demo-gh-vercel-2",
                title="AI Systems Engineer",
                company="Kestrel AI",
                url="https://boards.greenhouse.io/kestrel/jobs/900202",
                apply_url="https://boards.greenhouse.io/kestrel/jobs/900202",
                apply_method="ats",
                location="San Francisco, CA / Remote",
                remote_type="remote",
                employment_type="full_time",
                seniority="senior",
                salary_min=190000,
                salary_max=250000,
                salary_currency="USD",
                tags=["Python", "LLMs", "PyTorch", "FastAPI", "Vector DB"],
                posted_at=ago(48),
                description=(
                    "Productionize LLM evaluation pipelines and retrieval systems with Python, PyTorch, FastAPI, OpenAI API, "
                    "PostgreSQL, and Docker. Strong software engineering fundamentals required."
                ),
            ),
        ),
        (
            "ashby",
            NormalizedJob(
                external_id="demo-ash-1",
                title="Product Designer — Design Systems",
                company="Linearity Labs",
                url="https://jobs.ashbyhq.com/linearity/demo-designer",
                apply_url="https://jobs.ashbyhq.com/linearity/demo-designer/application",
                apply_method="ats",
                location="Remote — US / Europe",
                remote_type="remote",
                employment_type="full_time",
                seniority="senior",
                salary_min=140000,
                salary_max=175000,
                salary_currency="USD",
                tags=["Figma", "UI/UX", "Accessibility", "Design Systems"],
                posted_at=ago(60),
                description=(
                    "Craft crisp, high-density interfaces for technical operators using Figma, component tokens, "
                    "responsive design, and WCAG accessibility best practices."
                ),
            ),
        ),
        (
            "himalayas",
            NormalizedJob(
                external_id="demo-him-1",
                title="Engineering Manager — Core Platform",
                company="Canopy Data",
                url="https://himalayas.app/companies/canopy-data/jobs/em-core",
                apply_url="https://himalayas.app/companies/canopy-data/jobs/em-core",
                apply_method="external",
                location="Remote — Americas",
                remote_type="remote",
                employment_type="full_time",
                seniority="manager",
                salary_min=185000,
                salary_max=225000,
                salary_currency="USD",
                tags=["Leadership", "Mentoring", "Python", "System Design"],
                posted_at=ago(72),
                description=(
                    "Lead two platform squads (10 engineers) owning cloud infrastructure, internal APIs, and reliability. "
                    "Prior experience managing distributed engineering teams and Python/Go backends expected."
                ),
            ),
        ),
        (
            "lever",
            NormalizedJob(
                external_id="demo-lev-2",
                title="Senior Go Distributed Systems Engineer",
                company="MeshRoute",
                url="https://jobs.lever.co/meshroute/demo-go-systems",
                apply_url="https://jobs.lever.co/meshroute/demo-go-systems/apply",
                apply_method="ats",
                location="London, UK",
                remote_type="onsite",
                employment_type="full_time",
                seniority="senior",
                salary_min=95000,
                salary_max=125000,
                salary_currency="GBP",
                tags=["Go", "gRPC", "Kubernetes", "Redis", "System Design"],
                posted_at=ago(96),
                description=(
                    "Build ultra-low-latency network proxies and control planes in Go, gRPC, Redis, and Kubernetes "
                    "from our central London office."
                ),
            ),
        ),
        (
            "weworkremotely",
            NormalizedJob(
                external_id="demo-wwr-2",
                title="Junior QA Automation Engineer",
                company="ClearCheck Software",
                url="https://weworkremotely.com/remote-jobs/demo-clearcheck-qa",
                apply_url="https://weworkremotely.com/remote-jobs/demo-clearcheck-qa",
                apply_method="external",
                location="Remote",
                remote_type="remote",
                employment_type="full_time",
                seniority="entry",
                salary_min=65000,
                salary_max=82000,
                salary_currency="USD",
                tags=["Playwright", "Cypress", "Testing", "CI/CD", "JavaScript"],
                posted_at=ago(110),
                description=(
                    "Write reliable end-to-end test suites using Playwright, Cypress, JavaScript, and GitHub Actions "
                    "to protect weekly production releases."
                ),
            ),
        ),
        (
            "arbeitnow",
            NormalizedJob(
                external_id="demo-arb-2",
                title="Data Analyst — Growth & Retention",
                company="BrightPath Analytics",
                url="https://www.arbeitnow.com/jobs/demo-brightpath-data",
                apply_url="https://www.arbeitnow.com/jobs/demo-brightpath-data",
                apply_method="external",
                location="Amsterdam, Netherlands (Hybrid)",
                remote_type="hybrid",
                employment_type="contract",
                seniority="mid",
                salary_min=75000,
                salary_max=92000,
                salary_currency="EUR",
                tags=["SQL", "Python", "dbt", "Looker", "Data Analysis"],
                posted_at=ago(130),
                description=(
                    "Analyze funnel conversion, cohorts, and retention metrics using SQL, Python, dbt, Snowflake, "
                    "and Looker in close collaboration with Product and Marketing."
                ),
            ),
        ),
    ]


def cmd_migrate(_args) -> int:
    applied = migrate(get_database())
    print(f"Applied migrations: {applied or 'none (up to date)'}")
    return 0


def cmd_create_admin(args) -> int:
    migrate(get_database())
    email = args.email.strip().lower()
    with session_scope() as db:
        existing = db.find_one("users", {"email": email})
        if existing:
            db.update("users", existing["id"], {"role": "admin", "password_hash": hash_password(args.password), "is_active": True})
            print(f"Promoted existing user {email} to admin.")
        else:
            user = db.insert(
                "users",
                {
                    "email": email,
                    "password_hash": hash_password(args.password),
                    "full_name": args.name or "Administrator",
                    "role": "admin",
                    "plan": "team",
                },
            )
            provision_user(db, user)
            print(f"Created admin account {email}.")
    return 0


def cmd_generate_keys(_args) -> int:
    print(f"SECRET_KEY={secrets.token_urlsafe(48)}")
    print(f"ENCRYPTION_KEY={crypto.generate_key()}")
    return 0


def cmd_run_task(args) -> int:
    migrate(get_database())
    tasks.load_all()
    payload = json.loads(args.payload) if args.payload else {}
    handler = queue.HANDLERS.get(args.kind)
    if handler is None:
        print(f"Unknown task kind '{args.kind}'. Available: {', '.join(sorted(queue.HANDLERS))}", file=sys.stderr)
        return 1
    ctx = queue.TaskContext(task_id="cli", kind=args.kind, attempt=1, user_id=payload.get("user_id"))
    result = handler(payload, ctx)
    print(json.dumps({"ok": True, "kind": args.kind, "result": result}, default=str))
    return 0


def cmd_seed_demo_jobs(args) -> int:
    migrate(get_database())
    demo = _demo_jobs()
    with session_scope() as db:
        job_rows = []
        for source_key, nj in demo:
            job_rows.extend(jobs_svc.upsert_jobs(db, [nj], source_key))
        if args.email:
            users = [u for u in [db.find_one("users", {"email": args.email.strip().lower()})] if u]
            if not users:
                print(f"User {args.email} not found.", file=sys.stderr)
                return 1
        else:
            users = db.find("users", {"is_active": True})
        total_attached = 0
        for user in users:
            uid = user["id"]
            attached = jobs_svc.attach_jobs(db, uid, job_rows, "demo", apply_filters=False)
            total_attached += len(attached)
            full_profile = profile_svc.get_full_profile(db, uid)
            prefs = db.find_one("job_preferences", {"user_id": uid}) or db.insert("job_preferences", {"user_id": uid})
            ujs = db.all("SELECT * FROM user_jobs WHERE user_id = ? AND status NOT IN ('dismissed', 'archived')", [uid])
            jobs_by_id = {j["id"]: j for j in job_rows}
            for uj in ujs:
                job = jobs_by_id.get(uj["job_id"])
                if not job:
                    continue
                scored = matching.score_job(full_profile, prefs, job)
                db.update(
                    "user_jobs",
                    uj["id"],
                    {
                        "match_score": scored["score"],
                        "match_breakdown": scored["breakdown"],
                        "match_reasons": scored["reasons"],
                        "match_gaps": scored["gaps"],
                        "match_engine": scored["engine"],
                        "match_summary": scored["summary"],
                    },
                    user_id=uid,
                )
        print(f"Seeded {len(job_rows)} demo jobs across {len(users)} user(s) ({total_attached} new attachments).")
    return 0


def cmd_import_resume(args) -> int:
    from pathlib import Path
    from app.services import resume_parser, storage

    migrate(get_database())
    path = Path(args.file)
    if not path.is_file():
        print(f"File not found: {path}", file=sys.stderr)
        return 1
    raw = path.read_bytes()
    ctype = storage.guess_type(path.name, None)
    parsed_res = resume_parser.parse_resume(content=raw, filename=path.name, content_type=ctype)
    with session_scope() as db:
        user = db.find_one("users", {"email": args.email.strip().lower()})
        if not user:
            print(f"User {args.email} not found.", file=sys.stderr)
            return 1
        stored = storage.save_bytes(
            db,
            user_id=user["id"],
            kind="resume_upload",
            filename=path.name,
            content=raw,
            content_type=ctype,
        )
        applied = profile_svc.apply_parsed_resume(
            db,
            user,
            parsed_res["parsed"],
            mode=args.mode,
            create_resume=not args.no_resume,
            file_id=stored["id"],
        )
    print(
        json.dumps(
            {
                "user_email": args.email.strip().lower(),
                "mode": args.mode,
                "engine": parsed_res["engine"],
                "counts": applied["counts"],
                "resume_id": applied["resume_id"],
                "completeness": applied["profile"]["completeness"],
                "warnings": parsed_res["warnings"],
            },
            indent=2,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="careerbunker", description="CareerBunker management CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("migrate", help="Apply database migrations").set_defaults(func=cmd_migrate)
    sub.add_parser("worker", help="Run background task workers").set_defaults(func=lambda _a: (migrate(get_database()), runner.run_forever(with_scheduler=False))[1] or 0)
    sub.add_parser("scheduler", help="Run leader-elected scheduler").set_defaults(func=lambda _a: (migrate(get_database()), runner.run_scheduler_only())[1] or 0)
    sub.add_parser("run-all", help="Run workers and scheduler together").set_defaults(func=lambda _a: (migrate(get_database()), runner.run_forever(with_scheduler=True))[1] or 0)

    p_admin = sub.add_parser("create-admin", help="Create or promote an admin user")
    p_admin.add_argument("--email", required=True)
    p_admin.add_argument("--password", required=True)
    p_admin.add_argument("--name", default="Administrator")
    p_admin.set_defaults(func=cmd_create_admin)

    sub.add_parser("generate-keys", help="Generate SECRET_KEY and ENCRYPTION_KEY").set_defaults(func=cmd_generate_keys)

    p_task = sub.add_parser("run-task", help="Execute a background task handler synchronously")
    p_task.add_argument("kind")
    p_task.add_argument("payload", nargs="?", default="{}")
    p_task.set_defaults(func=cmd_run_task)

    p_seed = sub.add_parser("seed-demo-jobs", help="Seed realistic demo jobs and score them for users")
    p_seed.add_argument("--email", default=None, help="Limit attachment to a specific user email")
    p_seed.set_defaults(func=cmd_seed_demo_jobs)

    p_imp = sub.add_parser("import-resume", help="Parse a resume file and import it as an unverified profile draft")
    p_imp.add_argument("--email", required=True)
    p_imp.add_argument("--file", required=True)
    p_imp.add_argument("--mode", choices=("merge", "replace"), default="merge")
    p_imp.add_argument("--no-resume", action="store_true", help="Do not create a resume builder entry")
    p_imp.set_defaults(func=cmd_import_resume)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
