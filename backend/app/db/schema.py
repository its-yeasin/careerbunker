"""Declarative schema — the single source of truth for CareerBunker's tables.

Tables are declared with a tiny DSL that renders portable DDL for SQLite and
PostgreSQL and tells the data layer how to (de)serialize JSON / boolean
columns.  Conventions:

* Primary keys are UUID4 strings (``id``).
* Timestamps are ISO-8601 UTC strings (``YYYY-MM-DDTHH:MM:SSZ``) — sortable
  and identical on both engines.  Dates are ``YYYY-MM-DD``.
* JSON is stored as TEXT and transparently encoded/decoded.
* Booleans are stored as INTEGER 0/1 and decoded to ``bool``.
* Every table holding user data has ``user_id`` → multi-tenant by design.

A column name must have the same logical type in every table so that
arbitrary query results can be decoded by column name.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple


@dataclass
class Col:
    name: str
    type: str  # id|text|int|float|bool|json|datetime|date
    nullable: bool = True
    default: Any = None  # python-side default (callable or value)
    unique: bool = False
    index: bool = False
    references: Optional[Tuple[str, str]] = None  # (table, on_delete)
    primary_key: bool = False


@dataclass
class Table:
    name: str
    cols: List[Col]
    indexes: List[Tuple[str, Sequence[str], bool]] = field(default_factory=list)  # (name, cols, unique)
    timestamps: Any = True  # True → created_at + updated_at · "created" → created_at only · False → none

    def __post_init__(self) -> None:
        names = {c.name for c in self.cols}
        if self.timestamps:
            if "created_at" not in names:
                self.cols.append(Col("created_at", "datetime", nullable=False))
            if self.timestamps is True and "updated_at" not in names:
                self.cols.append(Col("updated_at", "datetime", nullable=False))
        self.by_name: Dict[str, Col] = {c.name: c for c in self.cols}

    @property
    def column_names(self) -> List[str]:
        return [c.name for c in self.cols]


def _list() -> list:
    return []


def _dict() -> dict:
    return {}


def ID() -> Col:
    return Col("id", "id", nullable=False, primary_key=True)


def UserFK(nullable: bool = False, index: bool = True, unique: bool = False) -> Col:
    return Col("user_id", "id", nullable=nullable, index=index, unique=unique, references=("users", "CASCADE"))


def FK(name: str, table: str, on_delete: str = "SET NULL", nullable: bool = True, index: bool = True) -> Col:
    return Col(name, "id", nullable=nullable, index=index, references=(table, on_delete))


def T(name: str, default: Any = "", nullable: bool = True, **kw) -> Col:
    return Col(name, "text", nullable=nullable, default=default, **kw)


def I(name: str, default: Any = None, nullable: bool = True, **kw) -> Col:  # noqa: E743
    return Col(name, "int", nullable=nullable, default=default, **kw)


def F(name: str, default: Any = None) -> Col:
    return Col(name, "float", default=default)


def B(name: str, default: Optional[bool] = False, nullable: bool = False) -> Col:
    return Col(name, "bool", nullable=nullable if default is not None else True, default=default)


def J(name: str, default=_list) -> Col:
    return Col(name, "json", nullable=False, default=default)


def DT(name: str, nullable: bool = True, **kw) -> Col:
    return Col(name, "datetime", nullable=nullable, **kw)


def D(name: str) -> Col:
    return Col(name, "date")


# ════════════════════════════════════════════════════════════════════════════
# Tables
# ════════════════════════════════════════════════════════════════════════════
TABLES: List[Table] = [
    # ── Identity ────────────────────────────────────────────────────────────
    Table(
        "users",
        [
            ID(),
            T("email", nullable=False, unique=True),
            T("password_hash", nullable=False),
            T("full_name", ""),
            T("role", "user", nullable=False),  # user|admin
            T("plan", "free", nullable=False),  # free|pro|team
            B("is_active", True),
            DT("email_verified_at"),
            DT("last_login_at"),
            T("timezone", "UTC"),
            B("onboarding_completed", False),
            I("token_version", 0, nullable=False),
        ],
    ),
    Table(
        "auth_sessions",
        [
            ID(),
            UserFK(),
            T("token_hash", nullable=False, unique=True),
            T("user_agent", ""),
            T("ip_address", ""),
            DT("last_used_at"),
            DT("expires_at", nullable=False),
            DT("revoked_at"),
        ],
    ),
    Table(
        "user_tokens",
        [
            ID(),
            UserFK(),
            T("purpose", nullable=False),  # verify_email|reset_password
            T("token_hash", nullable=False, unique=True),
            DT("expires_at", nullable=False),
            DT("used_at"),
        ],
    ),
    # ── Candidate profile ───────────────────────────────────────────────────
    Table(
        "candidate_profiles",
        [
            ID(),
            UserFK(unique=True),
            T("full_name"),
            T("headline"),
            T("email"),
            T("phone"),
            T("location"),
            T("city"),
            T("country"),
            T("timezone"),
            T("website"),
            T("linkedin_url"),
            T("github_url"),
            T("portfolio_url"),
            T("summary"),
            F("years_experience"),
            J("work_authorization"),  # [{"country","status","note"}]
            B("requires_sponsorship", None),
            B("willing_to_relocate", None),
            T("availability"),
            I("notice_period_days"),
            D("earliest_start_date"),
            I("salary_expectation_min"),
            I("salary_expectation_max"),
            T("salary_currency", "USD"),
            T("salary_period", "year"),
            J("languages"),  # [{"name","level"}]
            J("verified_fields", _dict),  # {"phone": true, ...}
            I("completeness", 0),
            T("source", "manual"),  # manual|resume_import
        ],
    ),
    Table(
        "experiences",
        [
            ID(),
            UserFK(),
            T("company", nullable=False),
            T("title", nullable=False),
            T("location"),
            T("employment_type"),
            D("start_date"),
            D("end_date"),
            B("is_current", False),
            T("description"),
            J("highlights"),
            J("technologies"),
            I("sort_order", 0, nullable=False),
            B("verified", False),
        ],
    ),
    Table(
        "educations",
        [
            ID(),
            UserFK(),
            T("institution", nullable=False),
            T("degree"),
            T("field_of_study"),
            D("start_date"),
            D("end_date"),
            T("grade"),
            T("description"),
            I("sort_order", 0, nullable=False),
            B("verified", False),
        ],
    ),
    Table(
        "skills",
        [
            ID(),
            UserFK(),
            T("name", nullable=False),
            T("category", "technical"),  # technical|language|framework|tool|database|cloud|soft|domain
            T("level"),  # beginner|intermediate|advanced|expert
            F("years"),
            I("sort_order", 0, nullable=False),
            B("verified", False),
        ],
    ),
    Table(
        "projects",
        [
            ID(),
            UserFK(),
            T("name", nullable=False),
            T("role"),
            T("url"),
            T("description"),
            J("technologies"),
            D("start_date"),
            D("end_date"),
            I("sort_order", 0, nullable=False),
            B("verified", False),
        ],
    ),
    Table(
        "certifications",
        [
            ID(),
            UserFK(),
            T("name", nullable=False),
            T("issuer"),
            D("issued_date"),
            D("expires_date"),
            T("credential_url"),
            I("sort_order", 0, nullable=False),
            B("verified", False),
        ],
    ),
    Table(
        "job_preferences",
        [
            ID(),
            UserFK(unique=True),
            J("target_titles"),
            J("keywords"),
            J("excluded_keywords"),
            J("locations"),
            T("remote_preference", "remote"),  # remote|hybrid|onsite|any
            J("employment_types", lambda: ["full_time"]),
            J("seniority_levels"),
            I("min_salary"),
            T("salary_currency", "USD"),
            J("industries"),
            J("preferred_companies"),
            J("excluded_companies"),
            B("needs_visa_sponsorship", False),
            J("timezones"),
            I("min_match_score", 55, nullable=False),
            I("max_job_age_days", 30, nullable=False),
        ],
    ),
    # ── Jobs ────────────────────────────────────────────────────────────────
    Table(
        "jobs",
        [
            ID(),
            T("source", nullable=False, index=True),
            T("external_id", nullable=False),
            T("fingerprint", nullable=False, index=True),
            T("url", nullable=False),
            T("apply_url"),
            T("apply_email"),
            T("apply_method", "external"),  # external|email|ats
            T("title", nullable=False),
            T("company", ""),
            T("company_url"),
            T("company_logo"),
            T("location"),
            T("remote_type", "unknown"),  # remote|hybrid|onsite|unknown
            T("employment_type"),
            T("seniority"),
            I("salary_min"),
            I("salary_max"),
            T("salary_currency", None),
            T("description"),
            T("description_html"),
            J("tags"),
            DT("posted_at", index=True),
            DT("expires_at"),
            B("is_active", True),
            J("raw", _dict),
        ],
        indexes=[("uq_jobs_source_external", ("source", "external_id"), True)],
    ),
    Table(
        "user_jobs",
        [
            ID(),
            UserFK(index=False),
            FK("job_id", "jobs", "CASCADE", nullable=False),
            T("status", "new", nullable=False),  # new|viewed|saved|shortlisted|queued|applied|dismissed|archived
            I("match_score", 0, nullable=False),
            J("match_breakdown", _dict),
            J("match_reasons"),
            J("match_gaps"),
            T("match_engine", "local"),
            T("match_summary"),
            T("priority", "normal"),  # low|normal|high|urgent
            J("labels"),
            T("category"),
            T("notes"),
            DT("notified_at"),
            DT("saved_at"),
            DT("dismissed_at"),
            T("discovered_via"),
        ],
        indexes=[
            ("uq_user_jobs_user_job", ("user_id", "job_id"), True),
            ("ix_user_jobs_user_status", ("user_id", "status"), False),
            ("ix_user_jobs_user_score", ("user_id", "match_score"), False),
        ],
    ),
    # ── Documents ───────────────────────────────────────────────────────────
    Table(
        "stored_files",
        [
            ID(),
            UserFK(nullable=True),
            T("kind", nullable=False),  # resume_upload|resume_export|cover_letter_export|attachment
            T("filename", nullable=False),
            T("content_type", nullable=False),
            I("size_bytes", 0, nullable=False),
            T("storage_backend", nullable=False),
            T("storage_key", nullable=False),
            T("sha256"),
        ],
    ),
    Table(
        "resumes",
        [
            ID(),
            UserFK(),
            T("title", nullable=False),
            T("target_role"),
            T("template", "bunker"),  # bunker|classic|compact
            B("is_default", False),
            J("content", _dict),
            FK("source_file_id", "stored_files"),
            FK("job_id", "jobs"),
            I("ats_score"),
            J("ats_report", _dict),
        ],
    ),
    Table(
        "cover_letters",
        [
            ID(),
            UserFK(),
            FK("job_id", "jobs"),
            FK("resume_id", "resumes"),
            T("title", nullable=False),
            T("body", ""),
            T("tone", "professional"),
            T("generated_by", "manual"),  # manual|template|ai|local
            B("is_template", False),
            T("status", "draft"),  # draft|approved
        ],
    ),
    Table(
        "answer_entries",
        [
            ID(),
            UserFK(),
            T("question", nullable=False),
            T("question_key", index=True),
            T("answer", ""),
            T("answer_type", "text"),  # text|yes_no|number|choice|url|date
            T("category", "general"),
            T("platform", ""),  # "" = all platforms
            J("tags"),
            B("verified", False),
            I("usage_count", 0, nullable=False),
            DT("last_used_at"),
        ],
    ),
    # ── Applications ────────────────────────────────────────────────────────
    Table(
        "applications",
        [
            ID(),
            UserFK(index=False),
            FK("job_id", "jobs"),
            FK("user_job_id", "user_jobs"),
            FK("resume_id", "resumes"),
            FK("cover_letter_id", "cover_letters"),
            T("company", ""),
            T("role_title", ""),
            T("job_url"),
            T("status", "draft", nullable=False),
            T("mode", "manual", nullable=False),  # manual|approval|auto
            T("submission_method", "handoff"),  # handoff|email|webhook
            J("answers"),
            J("verification_issues"),
            I("match_score"),
            T("priority", "normal"),
            T("source"),
            T("external_ref"),
            DT("submitted_at"),
            DT("approved_at"),
            T("last_error"),
            I("attempts", 0, nullable=False),
            T("notes"),
            T("next_action"),
            DT("next_action_at"),
            T("salary_expectation"),
        ],
        indexes=[("ix_applications_user_status", ("user_id", "status"), False)],
    ),
    Table(
        "application_events",
        [
            ID(),
            UserFK(),
            FK("application_id", "applications", "CASCADE", nullable=False),
            T("event_type", nullable=False),  # created|status_change|note|submission|interview|offer|email
            T("from_status", None),
            T("to_status", None),
            T("message"),
            T("actor", "user"),
            J("data", _dict),
        ],
        timestamps="created",
    ),
    Table(
        "interviews",
        [
            ID(),
            UserFK(),
            FK("application_id", "applications", "CASCADE", nullable=False),
            T("round_name", "Interview"),
            T("interview_type", "video"),  # phone|video|onsite|technical|take_home|panel|hr
            DT("scheduled_at"),
            I("duration_minutes", 60),
            T("location"),
            T("interviewers"),
            T("preparation_notes"),
            T("feedback"),
            T("outcome", "pending"),  # pending|passed|failed|cancelled|rescheduled
            DT("reminder_sent_at"),
        ],
    ),
    Table(
        "offers",
        [
            ID(),
            UserFK(),
            FK("application_id", "applications", "CASCADE", nullable=False),
            I("base_salary"),
            T("currency", "USD"),
            T("salary_period", "year"),
            T("bonus"),
            T("equity"),
            T("benefits"),
            D("start_date"),
            D("decision_deadline"),
            T("status", "received"),  # received|negotiating|accepted|declined|expired
            T("notes"),
        ],
    ),
    # ── Integrations & automation ───────────────────────────────────────────
    Table(
        "platform_connections",
        [
            ID(),
            UserFK(index=False),
            T("source_key", nullable=False),
            B("enabled", True),
            T("status", "connected"),  # connected|error|disabled|needs_attention
            J("config", _dict),
            T("secrets_encrypted", None),
            DT("last_sync_at"),
            DT("last_success_at"),
            T("last_error"),
            I("jobs_found_total", 0, nullable=False),
        ],
        indexes=[("uq_platform_connections_user_source", ("user_id", "source_key"), True)],
    ),
    Table(
        "automation_settings",
        [
            ID(),
            UserFK(unique=True),
            B("discovery_enabled", True),
            I("discovery_interval_minutes", 120, nullable=False),
            B("matching_enabled", True),
            B("use_ai_matching", True),
            T("apply_mode", "approval", nullable=False),  # off|manual|approval|auto
            I("auto_queue_min_score", 75, nullable=False),
            I("auto_apply_min_score", 88, nullable=False),
            I("daily_application_cap", 10, nullable=False),
            B("auto_generate_cover_letters", True),
            B("require_cover_letter_review", True),
            DT("pause_until"),
            I("quiet_hours_start"),
            I("quiet_hours_end"),
            B("notify_in_app", True),
            B("notify_email", False),
            T("notify_webhook_url"),
            I("notify_min_match_score", 80, nullable=False),
            B("daily_digest", True),
            I("digest_hour", 8, nullable=False),
            DT("last_discovery_at"),
            DT("next_discovery_at"),
            DT("last_digest_at"),
        ],
    ),
    Table(
        "automation_runs",
        [
            ID(),
            UserFK(nullable=True, index=False),
            T("kind", nullable=False),  # discovery|matching|apply|digest|maintenance|import|reminders
            T("trigger", "schedule"),  # schedule|manual|admin|event
            T("status", "running", nullable=False),  # running|succeeded|failed|partial
            DT("started_at", nullable=False),
            DT("finished_at"),
            I("duration_ms"),
            J("stats", _dict),
            T("error"),
        ],
        indexes=[("ix_automation_runs_user_started", ("user_id", "started_at"), False)],
        timestamps=False,
    ),
    Table(
        "notifications",
        [
            ID(),
            UserFK(index=False),
            T("kind", nullable=False),  # job_match|application_update|interview|offer|automation|system|digest
            T("title", nullable=False),
            T("body"),
            T("link"),
            T("severity", "info"),  # info|success|warning|critical
            J("data", _dict),
            J("channels"),
            DT("read_at"),
        ],
        indexes=[("ix_notifications_user_created", ("user_id", "created_at"), False)],
    ),
    Table(
        "activity_logs",
        [
            ID(),
            UserFK(nullable=True, index=False),
            T("actor", "system"),  # user|system|admin|worker
            T("category", nullable=False),  # auth|discovery|matching|application|automation|profile|document|admin|error|notification|integration
            T("action", nullable=False),
            T("message"),
            T("level", "info"),  # debug|info|warning|error
            T("entity_type", None),
            T("entity_id", None),
            T("run_id", None),
            J("data", _dict),
        ],
        indexes=[
            ("ix_activity_logs_user_created", ("user_id", "created_at"), False),
            ("ix_activity_logs_category", ("category",), False),
        ],
        timestamps="created",
    ),
    Table(
        "usage_counters",
        [
            ID(),
            UserFK(index=False),
            T("metric", nullable=False),
            T("period", nullable=False),
            I("count", 0, nullable=False),
        ],
        indexes=[("uq_usage_counters_user_metric_period", ("user_id", "metric", "period"), True)],
    ),
    Table(
        "system_settings",
        [Col("key", "text", nullable=False, primary_key=True), Col("value", "json", nullable=False, default=_dict)],
    ),
    # ── Infrastructure ──────────────────────────────────────────────────────
    Table(
        "tasks",
        [
            ID(),
            T("kind", nullable=False),
            J("payload", _dict),
            T("status", "queued", nullable=False),  # queued|running|succeeded|failed|dead
            I("queue_priority", 100, nullable=False),  # lower runs first
            DT("run_at", nullable=False),
            I("attempts", 0, nullable=False),
            I("max_attempts", 3, nullable=False),
            T("locked_by", None),
            DT("locked_at"),
            DT("finished_at"),
            T("last_error"),
            Col("user_id", "id", nullable=True, index=True),
            T("dedupe_key", None),
        ],
        indexes=[
            ("ix_tasks_status_run_at", ("status", "queue_priority", "run_at"), False),
            ("ix_tasks_dedupe", ("dedupe_key", "status"), False),
        ],
    ),
    Table(
        "rate_limits",
        [Col("key", "text", nullable=False, primary_key=True), I("count", 0, nullable=False), DT("window_end", nullable=False)],
        timestamps=False,
    ),
    Table(
        "locks",
        [Col("name", "text", nullable=False, primary_key=True), T("owner", nullable=False), DT("expires_at", nullable=False)],
        timestamps=False,
    ),
]

TABLE_MAP: Dict[str, Table] = {t.name: t for t in TABLES}


def _build_column_types() -> Dict[str, str]:
    types: Dict[str, str] = {}
    for t in TABLES:
        for c in t.cols:
            prev = types.get(c.name)
            if prev and prev != c.type and {prev, c.type} != {"id", "text"}:
                raise RuntimeError(f"Column '{c.name}' has conflicting types {prev} / {c.type}")
            types.setdefault(c.name, c.type)
    return types


COLUMN_TYPES: Dict[str, str] = _build_column_types()


# ── DDL rendering ───────────────────────────────────────────────────────────
def _sql_type(col: Col, dialect: str) -> str:
    if col.type == "int" or col.type == "bool":
        return "BIGINT" if (dialect == "postgres" and col.type == "int") else "INTEGER"
    if col.type == "float":
        return "DOUBLE PRECISION" if dialect == "postgres" else "REAL"
    return "TEXT"


def render_create_table(table: Table, dialect: str) -> List[str]:
    parts: List[str] = []
    for c in table.cols:
        frag = f"{c.name} {_sql_type(c, dialect)}"
        if c.primary_key:
            frag += " PRIMARY KEY"
        elif not c.nullable:
            frag += " NOT NULL"
        if c.unique and not c.primary_key:
            frag += " UNIQUE"
        if c.references:
            ref_table, on_delete = c.references
            frag += f" REFERENCES {ref_table}(id) ON DELETE {on_delete}"
        parts.append(frag)
    stmts = [f"CREATE TABLE IF NOT EXISTS {table.name} (\n  " + ",\n  ".join(parts) + "\n)"]
    for c in table.cols:
        if c.index and not c.unique and not c.primary_key:
            stmts.append(f"CREATE INDEX IF NOT EXISTS ix_{table.name}_{c.name} ON {table.name} ({c.name})")
    for name, cols, unique in table.indexes:
        stmts.append(f"CREATE {'UNIQUE ' if unique else ''}INDEX IF NOT EXISTS {name} ON {table.name} ({', '.join(cols)})")
    return stmts
