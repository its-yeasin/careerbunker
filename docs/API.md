# CareerBunker API contract

All endpoints are served under `/api`. JSON in/out. Authenticated endpoints need
`Authorization: Bearer <access_token>` (obtained from `/api/auth/login|register|refresh`).

## Conventions

* **IDs** are opaque strings. **Timestamps** are ISO-8601 UTC strings `YYYY-MM-DDTHH:MM:SSZ`; dates `YYYY-MM-DD`.
* **Errors**: `{"error": {"code": "not_found", "message": "Human readable", "details": {...}}}` with HTTP 400/401/402/403/404/409/422/429.
  Validation errors → 422 `validation_error`, `details.fields = [{"field": "body.x", "message": "..."}]`.
* **Paginated lists** (`?page=1&page_size=25`, max 100) return
  `{"items": [...], "total": 123, "page": 1, "page_size": 25, "pages": 5}` (built with `Page.wrap`).
* Non-paginated lists return `{"items": [...]}`.
* Delete endpoints return `{"ok": true}`.
* Rows are returned as stored (decoded JSON / bool columns) minus secrets (`password_hash`, `secrets_encrypted`, `token_hash`).
* Every user-scoped query MUST filter by `user_id` of the current user (multi-tenant isolation).
* Mutations that matter are written to `activity_logs` via `app.services.activity.record(...)`.
* **Verification rule**: anything imported from a resume or drafted by AI is stored with `verified=false`.
  Only an explicit user action sets `verified=true`. Automated submission requires verified data (see Applications).

---

## Meta — `routes/meta.py`
`GET /meta` (public) →
```json
{"app_name":"CareerBunker","tagline":"Your Career Command Center.","version":"1.0.0",
 "environment":"production","registration_open":true,"email_enabled":false,
 "ai":{"provider":"local","available":false,"model":null},
 "plans":[{"key":"free","name":"Recruit","price_monthly":0,"limits":{...},"features":["..."]}],
 "sources_count": 18}
```

## Auth — `routes/auth.py` (done)
`POST /auth/register {email,password,full_name}` → 201 `{access_token, token_type, expires_in, user}` (sets refresh cookie) ·
`POST /auth/login {email,password}` · `POST /auth/refresh` (cookie) · `POST /auth/logout` ·
`POST /auth/forgot-password {email}` · `POST /auth/reset-password {token,password}` · `POST /auth/verify-email {token}` ·
`POST /auth/resend-verification` · `GET /auth/me` → `{user}` · `PATCH /auth/me {full_name?,timezone?,onboarding_completed?}` → `{user}` ·
`POST /auth/change-password {current_password,new_password}` · `GET /auth/sessions` → `{items:[{id,user_agent,ip_address,created_at,last_used_at,current}]}` ·
`DELETE /auth/sessions/{id}` · `GET /auth/export` → JSON download of all user data · `DELETE /auth/me {password, confirm:"DELETE"}`.

`user` = `{id,email,full_name,role,plan,is_active,email_verified,timezone,onboarding_completed,created_at,last_login_at}`.

---

## Candidate profile — `routes/profile.py`
`GET /profile` →
```json
{"profile": {candidate_profiles row},
 "experiences":[...], "educations":[...], "skills":[...], "projects":[...], "certifications":[...],
 "completeness": {"score": 72, "missing": ["phone","work_authorization"], "unverified_count": 14}}
```
`PUT /profile {any candidate_profiles field except id/user_id}` → same shape as GET. Editing a field via PUT marks it verified in `verified_fields` (user typed it) unless body contains `"_keep_unverified": true`.

Sections: `section ∈ experiences|educations|skills|projects|certifications`.
* `POST /profile/{section}` body = row fields → created row (user-created rows are `verified=true` unless `verified:false` passed).
* `PUT /profile/{section}/{id}` → updated row. `DELETE /profile/{section}/{id}`.
* `POST /profile/{section}/reorder {ids:[...]}` → `{ok:true}`.
* `POST /profile/verify {section:"profile"|section, ids?:[...], fields?:[...], all?:bool}` → GET shape. Marks rows/fields verified.

Resume import (seeds profile from the user's own resume):
* `POST /profile/import` multipart `file` (PDF/DOCX/TXT/MD, ≤10 MB) **or** JSON `{text}` →
  `{"file_id": "...|null", "text_preview": "first 2000 chars", "parsed": ParsedResume, "warnings": ["..."], "engine": "local|ai"}`
* `POST /profile/import/apply {parsed: ParsedResume, mode:"merge"|"replace", create_resume: true, file_id?}` →
  `{"profile": GET-shape, "resume_id": "...|null", "counts": {"experiences":3,...}}`. All imported data `verified=false`, profile.source=`resume_import`.

`ParsedResume`:
```json
{"full_name":"","headline":"","email":"","phone":"","location":"","website":"","linkedin_url":"","github_url":"","portfolio_url":"",
 "summary":"","years_experience":null,
 "experiences":[{"company":"","title":"","location":"","start_date":"YYYY-MM-01|null","end_date":null,"is_current":false,"description":"","highlights":[""],"technologies":[""]}],
 "educations":[{"institution":"","degree":"","field_of_study":"","start_date":null,"end_date":null,"grade":""}],
 "skills":[{"name":"","category":"technical"}],
 "projects":[{"name":"","url":"","description":"","technologies":[]}],
 "certifications":[{"name":"","issuer":"","issued_date":null}],
 "languages":[{"name":"","level":""}]}
```

## Job preferences — `routes/preferences.py`
`GET /preferences` → job_preferences row. `PUT /preferences {fields}` → row. Triggers `matching.user` re-score task (enqueue, dedupe).

## Answer library — `routes/answers.py`
* `GET /answers?q=&category=&platform=&verified=true|false` → `{items:[answer_entries rows], categories:["general","eligibility",...]}`
* `POST /answers {question, answer, answer_type, category, platform, tags, verified?}` → row (manual entries default `verified=true` when answer non-empty).
* `PUT /answers/{id}` → row (changing `answer` keeps verified only if body sets `verified`). `DELETE /answers/{id}`.
* `POST /answers/{id}/verify {verified:true|false}` → row.
* `POST /answers/match {questions:["Are you authorized to work in the US?", ...], platform?}` →
  `{items:[{question, match: row|null, confidence: 0..1}]}` (fuzzy token match against library).
* `POST /answers/draft {question, answer_type?}` → `{answer, engine:"ai|local", grounded_on:["experiences",...], verified:false}`; drafts are never auto-saved as verified. Uses only verified profile facts.

## Resumes — `routes/resumes.py`
`content` JSON (ResumeContent):
```json
{"basics":{"name","headline","email","phone","location","website","linkedin","github"},
 "summary":"", "skills":[{"group":"Languages","items":["Python"]}],
 "experience":[{"company","title","location","start","end","current":false,"bullets":[""]}],
 "education":[{"institution","degree","field","start","end","grade"}],
 "projects":[{"name","url","description","bullets":[],"technologies":[]}],
 "certifications":[{"name","issuer","date"}],
 "sections_order":["summary","skills","experience","projects","education","certifications"],
 "hidden_sections":[]}
```
* `GET /resumes` → `{items:[{id,title,target_role,template,is_default,ats_score,job_id,updated_at,created_at}]}`
* `POST /resumes {title, target_role?, template?, from_profile?:true, content?}` → full row (402 `plan_limit` when over plan resume limit).
* `GET /resumes/{id}` → full row. `PUT /resumes/{id} {title?,target_role?,template?,content?}` → row. `DELETE /resumes/{id}`.
* `POST /resumes/{id}/duplicate` → new row. `POST /resumes/{id}/default` → row. `POST /resumes/{id}/sync-profile` → row content rebuilt from profile.
* `POST /resumes/{id}/tailor {job_id}` (user_job id or job id) → new resume row tailored: reorders/filters existing bullets & skills by job relevance, rewrites summary only from existing facts (AI optional) — never invents employers, titles, dates, skills. Response includes `changes:[str]`.
* `GET /resumes/{id}/ats-check?job_id=` → `{score, checks:[{key,label,status:"pass|warn|fail",detail}], keywords:{matched:[],missing:[]}}`; persisted to ats_score/ats_report.
* `GET /resumes/{id}/export?format=pdf|docx|txt|json|md` → file download (Content-Disposition attachment). PDF is text-based (selectable, ATS-safe).
* `GET /resumes/templates` → `{items:[{key:"bunker",name,description}]}`.

## Cover letters — `routes/cover_letters.py`
* `GET /cover-letters?job_id=&status=` → `{items:[{id,title,job_id,resume_id,tone,generated_by,is_template,status,updated_at,company,role_title,excerpt}]}`
* `POST /cover-letters {title, body, job_id?, resume_id?, tone?, is_template?}` → row. `GET/PUT/DELETE /cover-letters/{id}`.
* `POST /cover-letters/generate {job_id, resume_id?, tone:"professional|warm|confident|concise", length:"short|medium|long", template_id?, extra_context?}` → row (status draft, generated_by ai|local). Counts toward `ai_generations_per_day` when AI used.
* `POST /cover-letters/{id}/approve` → row status approved. `GET /cover-letters/{id}/export?format=pdf|docx|txt`.
* Template placeholders: `{{company}} {{role}} {{name}} {{top_skills}} {{hiring_manager}}`.

---

## Jobs — `routes/jobs.py`
`UserJob` (list item / detail):
```json
{"id":"<user_job id>","job_id":"...","status":"new","match_score":82,"match_breakdown":{"skills":90,"title":80,"seniority":70,"location":100,"salary":60,"recency":90},
 "match_reasons":["Strong React/Next.js overlap"],"match_gaps":["Kubernetes not in profile"],"match_engine":"local","match_summary":"",
 "priority":"normal","labels":[],"category":null,"notes":null,"saved_at":null,"created_at":"...","discovered_via":"remoteok",
 "application_id": null,
 "job":{"id","source","source_name","url","apply_url","apply_method","title","company","company_logo","location","remote_type","employment_type","seniority","salary_min","salary_max","salary_currency","tags":[],"posted_at","description" /* list: truncated 400 chars, detail: full */,"description_html" /* detail only, sanitized */}}
```
* `GET /jobs?view=discovery|recommended|saved|shortlisted|dismissed|applied|all&q=&source=&remote=remote|hybrid|onsite&min_score=&status=&priority=&label=&posted_within=7&sort=score|newest|posted|company&page=` → paginated UserJob.
  `discovery` = all not dismissed/archived; `recommended` = score ≥ preferences.min_match_score & status in new|viewed; `saved` = saved|shortlisted.
* `GET /jobs/facets` → `{sources:[{key,name,count}], labels:[...], categories:[...], counts:{new,saved,shortlisted,queued,applied,dismissed,recommended}}`
* `GET /jobs/stats` → `{total, new_today, recommended, avg_score, by_source:[{key,name,count}], trend:[{date,count}] /* 14 days */}`
* `GET /jobs/{id}` → UserJob detail (marks `new`→`viewed`).
* `PATCH /jobs/{id} {status?, priority?, labels?, category?, notes?}` → UserJob.
* `POST /jobs/bulk {ids:[...], action:"save|shortlist|dismiss|archive|restore|queue|label|priority|category", value?}` → `{updated:n}`. `queue` creates applications (see apply prepare).
* `POST /jobs/import {url}` or `{title, company, url, location?, description, apply_url?, apply_email?, salary_min?, salary_max?, remote_type?}` → UserJob (fetches URL & parses JSON-LD JobPosting when allowed; falls back to manual fields; ATS URLs for greenhouse/lever/ashby are resolved via their public APIs).
* `POST /jobs/{id}/rematch` → UserJob (re-scored; AI if enabled & available).

## Platform connections — `routes/connections.py`
* `GET /connections/sources` → `{items:[SourceInfo]}`:
  `{key,name,kind:"api|feed|ats|crawler|inbox|assisted|manual",description,website,compliance:"...",supports_discovery:bool,supports_apply:bool,
    requires_config:bool, config_schema:[{key,label,type:"text|password|textarea|list|number|bool|select",required,placeholder,help,secret:bool,options?}], default_enabled:bool}`
  Keys: remoteok, weworkremotely, remotive, arbeitnow, himalayas, jobicy, greenhouse, lever, ashby, smartrecruiters, workable, career_pages, rss, email_alerts (IMAP), linkedin, indeed, wellfound, manual.
  LinkedIn/Indeed/Wellfound are `assisted`: discovery only via their official job-alert emails (email_alerts) or user-imported links; no scraping, no automated applying.
* `GET /connections` → `{items:[{source_key,enabled,status,config,secrets_set:["imap_password"],last_sync_at,last_success_at,last_error,jobs_found_total,source:SourceInfo}]}` (one per configured connection).
* `PUT /connections/{source_key} {enabled?, config?, secrets?}` → connection. Secrets Fernet-encrypted, never returned. Checks plan `connections` limit.
* `DELETE /connections/{source_key}`. `POST /connections/{source_key}/test` → `{ok, message, sample:[{title,company,url}]}`.
* `POST /connections/{source_key}/sync` → `{task_id}` (enqueues discovery for that source).

## Automation — `routes/automation.py`
* `GET /automation/settings` → automation_settings row + `plan_limits`. `PUT /automation/settings {fields}` → row (validates apply_mode, intervals ≥ plan min, thresholds 0–100, caps ≤ plan cap). Turning on `auto` requires body `acknowledge_auto_apply: true` the first time.
* `GET /automation/status` → `{paused:bool, pause_until, discovery_enabled, apply_mode, next_discovery_at, last_discovery_at, queue_pending /* applications pending_approval */, tasks_queued, applications_today, daily_cap, worker:{alive:bool,last_heartbeat}}`
* `POST /automation/run {kind:"discovery|matching|apply|digest"}` → `{task_id}` (rate limited).
* `POST /automation/pause {hours?:24|null(indefinite)}` / `POST /automation/resume` → status.
* `GET /automation/runs?kind=&status=&page=` → paginated automation_runs.

---

## Applications — `routes/applications.py`
`Application` = applications row + `{job: {id,title,company,url,apply_url,apply_method,source,location,remote_type,company_logo}|null, resume:{id,title}|null, cover_letter:{id,title,status}|null}`.
* `GET /applications?status=&q=&mode=&page=&sort=updated|created|score` → paginated.
* `GET /applications/queue` → `{items:[Application with status in pending_approval|approved|needs_manual_action|failed|draft], counts:{...}}`.
* `GET /applications/pipeline` → `{columns:[{status,label,items:[Application]}]}` statuses: submitted, interviewing, offer, accepted, rejected, withdrawn (+ needs_manual_action).
* `POST /applications {user_job_id | job_id, resume_id?, cover_letter_id?, mode?:"manual|approval|auto", notes?}` → Application (status `draft`; runs prepare: picks default/tailored resume, cover letter (generate if automation setting on), maps answers from library, runs verification gate → status `pending_approval` (or `needs_manual_action` if issues)). Also `POST /applications {company, role_title, job_url, status:"submitted", submitted_at?}` to log an externally-made application manually.
* `GET /applications/{id}` → Application + `{events:[...], interviews:[...], offers:[...], packet:Packet}`.
* `PATCH /applications/{id} {status?, notes?, resume_id?, cover_letter_id?, answers?, priority?, next_action?, next_action_at?, salary_expectation?, external_ref?, submission_method?}` → Application; status changes write `application_events` and notifications.
* `POST /applications/{id}/approve` → enqueues `apply.process` → returns Application (status `approved`). Blocked (409 `verification_required`) if verification issues remain.
* `POST /applications/{id}/reject` (user declines to apply) → status withdrawn.
* `POST /applications/{id}/mark-submitted {submitted_at?, external_ref?}` → status submitted (manual handoff completion).
* `POST /applications/{id}/recheck` → reruns verification gate.
* `POST /applications/{id}/events {message}` → event (note). `DELETE /applications/{id}`.
* `GET /applications/{id}/packet` → `Packet` = `{job, resume:{id,title,download_url}, cover_letter:{id,body}, answers:[{question,answer,verified,source:"library|profile|missing"}], profile_fields:{name,email,phone,location,linkedin_url,...}, instructions:[...], apply_url}` used by the handoff UI (copy buttons).
* Verification gate issues: `[{code:"unverified_answer|missing_answer|unverified_profile_field|missing_resume|unapproved_cover_letter|low_score|daily_cap|unsupported_auto", message, field?}]`.
* Submission methods: `handoff` (user applies on the employer site using packet, then marks submitted — default, works everywhere), `email` (sends resume/cover letter from the user's own SMTP when job has `apply_email` and user configured SMTP in connections → `email_smtp`), `webhook` (posts packet to the user's own automation endpoint). Auto mode only submits via email/webhook with zero verification issues, score ≥ auto_apply_min_score, under daily cap.

## Interviews & offers — `routes/interviews.py`
* `GET /interviews?upcoming=true|false&application_id=` → `{items:[interview row + {application:{id,company,role_title,status}}]}`.
* `POST /interviews {application_id, round_name, interview_type, scheduled_at, duration_minutes, location, interviewers, preparation_notes}` → row (sets application status `interviewing` if earlier stage). `PUT/DELETE /interviews/{id}`.
* `GET /interviews/{id}/ics` → text/calendar download.
* `GET /offers` → `{items:[offer + application]}`; `POST /offers {application_id, ...}` (sets application `offer`), `PUT/DELETE /offers/{id}`.

## Notifications — `routes/notifications.py`
* `GET /notifications?unread=true&kind=&page=` → paginated notification rows.
* `GET /notifications/unread-count` → `{count}`.
* `POST /notifications/{id}/read`, `POST /notifications/read-all` → `{ok, count?}`. `DELETE /notifications/{id}`.
* `POST /notifications/test` → sends a test notification over all enabled channels → `{ok, channels:[...]}`.

## Activity — `routes/activity.py`
* `GET /activity?category=&level=&q=&run_id=&page=` → paginated activity_logs (user scoped).
* `GET /activity/categories` → `{items:[...]}`.

## Dashboard — `routes/dashboard.py`
`GET /dashboard/overview` →
```json
{"stats":{"jobs_discovered":0,"new_today":0,"recommended":0,"saved":0,"pending_approval":0,"applications_total":0,"submitted_30d":0,"interviews_upcoming":0,"offers":0,"response_rate":0.0},
 "pipeline":[{"status":"submitted","label":"Submitted","count":0}],
 "top_matches":[UserJob x5],
 "upcoming_interviews":[interview + application x5],
 "recent_activity":[activity x8],
 "discovery_trend":[{"date":"2026-12-01","count":0}],
 "applications_trend":[{"date":"...","count":0}],
 "automation": /automation/status shape,
 "profile_completeness":{"score":0,"missing":[]},
 "setup_checklist":[{"key":"import_resume","label":"Import your resume","done":false,"link":"/onboarding"},
                    {"key":"verify_profile","label":"Verify profile facts","done":false,"link":"/app/profile"},
                    {"key":"preferences","label":"Set job preferences","done":false,"link":"/app/preferences"},
                    {"key":"answers","label":"Verify application answers","done":false,"link":"/app/answers"},
                    {"key":"resume","label":"Create an ATS resume","done":false,"link":"/app/resumes"},
                    {"key":"connections","label":"Connect job sources","done":false,"link":"/app/connections"},
                    {"key":"automation","label":"Configure autopilot","done":false,"link":"/app/automation"}]}
```

## Admin — `routes/admin.py` (role=admin)
* `GET /admin/overview` → `{users:{total,active,new_7d,by_plan:{free,pro,team}}, jobs:{total,active,new_24h}, applications:{total,submitted_7d}, tasks:{queued,running,failed,dead}, runs_24h:{succeeded,failed}, worker:{alive,last_heartbeat}, signups_trend:[{date,count}], system:{version,environment,database:"sqlite|postgres",ai:{...},email_enabled,storage}}`
* `GET /admin/users?q=&role=&plan=&page=` → paginated users (+ counts jobs/applications). `GET /admin/users/{id}` → `{user, stats, recent_activity}`.
* `PATCH /admin/users/{id} {role?, plan?, is_active?, email_verified?}` → user. `POST /admin/users/{id}/revoke-sessions`. `DELETE /admin/users/{id}` (cannot delete self).
* `GET /admin/tasks?status=&kind=&page=` · `POST /admin/tasks/{id}/retry` · `DELETE /admin/tasks/{id}`.
* `GET /admin/runs?kind=&status=&page=` (all users). `GET /admin/activity?category=&level=&user_id=&q=&page=`.
* `GET /admin/sources` → `{items:[{key,name,kind,connections,enabled_connections,errors,jobs_total,jobs_7d,last_success_at}]}`.
* `GET /admin/settings` → `{registration_open, maintenance_mode, maintenance_message, default_plan, global_auto_apply_enabled, discovery_min_interval_minutes, announcement}`; `PUT /admin/settings` → same (stored in `system_settings`, key `global`).
* `POST /admin/maintenance {action:"purge_tasks|cleanup|run_scheduler_tick|reindex_fingerprints"}` → `{ok, result}`.

---

## Background tasks (kinds)
`discovery.user {user_id, source_key?}` · `discovery.tick` · `matching.user {user_id, user_job_ids?}` · `apply.auto_queue {user_id}` ·
`apply.process {application_id}` · `notification.deliver {notification_id}` · `digest.user {user_id}` · `reminders.interviews` ·
`maintenance.cleanup`. Scheduler (leader-locked) enqueues due discovery per user (`automation_settings.next_discovery_at`), digests at `digest_hour` in the user timezone, interview reminders every 15 min, cleanup hourly. Worker heartbeat stored in `system_settings` key `worker_heartbeat` `{worker_id, at}`.
