// Shared kit for the Operations, Systems and Admin pages.
// Small, dependency-free helpers built on the design-system primitives.
import { api } from "../lib/api.js";
import { attr, cx, html } from "../lib/dom.js";
import { fmtDate, fmtDateTime, fromLocalInput, statusLabel, timeAgo, titleCase, toLocalInput } from "../lib/format.js";
import { notifyError, openModal, toast } from "../lib/ui.js";
import { icon } from "../components/icons.js";
import { badge } from "../components/widgets.js";

// ── Async UX ────────────────────────────────────────────────────────────────
/** Run `fn` while showing a spinner on the triggering button. Prevents double-submits. */
export async function withBusy(el, fn) {
  const btn = el?.tagName === "FORM"
    ? el.querySelector("button[type=submit], button:not([type])")
    : el?.closest?.("button, .btn") || null;
  if (btn?.classList.contains("loading")) return undefined;
  btn?.classList.add("loading");
  btn?.setAttribute("aria-busy", "true");
  try {
    return await fn();
  } finally {
    btn?.classList.remove("loading");
    btn?.removeAttribute("aria-busy");
  }
}

/** Await an API call, toast success/failure. Returns the result or null on failure. */
export async function attempt(fn, { success = "", error = "" } = {}) {
  try {
    const r = await fn();
    if (success) toast(success, "success");
    return r ?? true;
  } catch (err) {
    notifyError(err, error || undefined);
    return null;
  }
}

/** Field-level validation messages from a 422 ApiError, as "field: message" lines. */
export function validationText(err) {
  const fields = err?.details?.fields;
  if (!Array.isArray(fields) || !fields.length) return err?.message || "Request failed";
  return fields.map((f) => `${String(f.field || "").replace(/^body\./, "")}: ${f.message}`).join(" · ");
}

// ── Small presentational helpers ────────────────────────────────────────────
export function timeCell(ts, { abs = false } = {}) {
  if (!ts) return html`<span class="faint">—</span>`;
  return html`<time class="ops-time" datetime="${ts}" title="${fmtDateTime(ts)}">${abs ? fmtDateTime(ts) : timeAgo(ts)}</time>`;
}

export function callout(tone, iconName, body, cls = "") {
  return html`<div class="${cx("callout", tone && `callout-${tone}`, cls)}">${icon(iconName, { size: 16 })}<div class="grow">${body}</div></div>`;
}

const LEVEL_TONES = { debug: "neutral", info: "info", success: "success", warning: "warning", error: "danger", critical: "danger" };
export const levelBadge = (level) => badge(String(level || "info").toUpperCase(), LEVEL_TONES[level] || "neutral", { cls: "ops-level" });

export function jsonBlock(value) {
  let text;
  try { text = JSON.stringify(value ?? {}, null, 2); } catch { text = String(value); }
  return html`<pre class="ops-json">${text}</pre>`;
}

/** Compact "key value" chips for run/task stats objects. */
export function statChips(stats) {
  const entries = Object.entries(stats || {}).filter(([, v]) => v !== null && v !== undefined && typeof v !== "object");
  if (!entries.length) return html`<span class="faint">—</span>`;
  return html`<span class="ops-statchips">${entries.slice(0, 6).map(([k, v]) => html`<span class="ops-statchip"><i>${titleCase(k)}</i><b>${v}</b></span>`)}</span>`;
}

export function durationLabel(ms) {
  if (ms === null || ms === undefined || ms === "") return "—";
  const n = Number(ms);
  if (n < 1000) return `${Math.round(n)} ms`;
  if (n < 60000) return `${(n / 1000).toFixed(1)} s`;
  return `${Math.floor(n / 60000)}m ${Math.round((n % 60000) / 1000)}s`;
}

export const hourLabel = (h) => {
  if (h === null || h === undefined || h === "") return "—";
  const d = new Date(2000, 0, 1, Number(h), 0);
  return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
};

/** Header label pairs for an application (works with or without the joined job). */
export function appTitle(app) {
  return app?.job?.title || app?.role_title || "Untitled role";
}
export function appCompany(app) {
  return app?.job?.company || app?.company || "Unknown company";
}

export const SUBMISSION_METHODS = {
  handoff: { label: "Handoff", icon: "user", help: "You apply on the employer site using the prepared packet, then mark it submitted." },
  email: { label: "Email", icon: "mail", help: "Sent from your own SMTP mailbox to the employer's application address." },
  webhook: { label: "Webhook", icon: "link", help: "Packet posted to your own automation endpoint." },
};

export const APPLY_MODES = {
  off: { label: "Off", icon: "pause", tone: "neutral", help: "Nothing is prepared automatically. Discovery and matching keep running." },
  manual: { label: "Manual", icon: "user", tone: "neutral", help: "You choose which jobs to queue. CareerBunker prepares the packet; you submit it yourself." },
  approval: { label: "Approval", icon: "checkCircle", tone: "info", help: "Strong matches are prepared and wait in the queue. Nothing is sent until you approve each one." },
  auto: { label: "Auto", icon: "bolt", tone: "warning", help: "Fully verified, high-scoring applications are submitted via your own email or webhook channel, within your daily cap." },
};

// ── Verification issues ─────────────────────────────────────────────────────
const ISSUE_META = {
  unverified_answer: { label: "Unverified answer", icon: "library" },
  missing_answer: { label: "Missing answer", icon: "library" },
  unverified_profile_field: { label: "Unverified profile field", icon: "user" },
  missing_resume: { label: "No resume attached", icon: "file" },
  unapproved_cover_letter: { label: "Cover letter not approved", icon: "mail" },
  low_score: { label: "Below score threshold", icon: "target" },
  daily_cap: { label: "Daily cap reached", icon: "clock" },
  unsupported_auto: { label: "Auto-submit unavailable", icon: "bolt" },
};

/** Where the user should go to resolve a verification issue. */
export function issueFix(issue, app = {}) {
  const id = app.id;
  switch (issue?.code) {
    case "unverified_answer":
    case "missing_answer":
      return id ? { href: `/app/applications/${id}#answers`, label: "Edit answers" } : { href: "/app/answers", label: "Answer library" };
    case "unverified_profile_field":
      return { href: "/app/profile", label: "Verify profile" };
    case "missing_resume":
      return id ? { href: `/app/applications/${id}#documents`, label: "Attach resume" } : { href: "/app/resumes", label: "Resumes" };
    case "unapproved_cover_letter":
      return app.cover_letter?.id ? { href: `/app/cover-letters/${app.cover_letter.id}`, label: "Review letter" } : { href: "/app/cover-letters", label: "Cover letters" };
    case "low_score":
      return app.user_job_id ? { href: `/app/jobs/${app.user_job_id}`, label: "View match" } : { href: "/app/preferences", label: "Preferences" };
    case "daily_cap":
      return { href: "/app/automation", label: "Automation limits" };
    case "unsupported_auto":
      return { href: "/app/connections", label: "Submission channels" };
    default:
      return id ? { href: `/app/applications/${id}`, label: "Open" } : null;
  }
}

export function issueList(issues = [], app = {}, { compact = false } = {}) {
  if (!issues?.length) return "";
  return html`<ul class="${cx("ops-issues", compact && "compact")}">${issues.map((it) => {
    const meta = ISSUE_META[it.code] || { label: titleCase(it.code || "Issue"), icon: "alert" };
    const fix = issueFix(it, app);
    return html`<li class="ops-issue">
      ${icon(meta.icon, { size: 14 })}
      <span class="grow"><b>${meta.label}</b>${it.message ? html` <span class="muted">— ${it.message}</span>` : ""}${it.field ? html` <code class="ops-field">${it.field}</code>` : ""}</span>
      ${fix ? html`<a class="ops-fix" href="${fix.href}">${fix.label} ${icon("arrowRight", { size: 12 })}</a>` : ""}
    </li>`;
  })}</ul>`;
}

// ── Option lists ────────────────────────────────────────────────────────────
export const APPLICATION_STATUSES = ["draft", "pending_approval", "needs_manual_action", "approved", "submitting", "submitted", "failed", "interviewing", "offer", "accepted", "rejected", "withdrawn"];
export const INTERVIEW_TYPES = ["phone", "video", "onsite", "technical", "behavioral", "panel", "take_home", "other"];
export const INTERVIEW_OUTCOMES = ["pending", "passed", "failed", "rescheduled", "cancelled"];
export const OFFER_STATUSES = ["received", "negotiating", "accepted", "declined", "expired"];

export function options(list, value, labeler = statusLabel) {
  return list.map((v) => {
    const o = typeof v === "object" ? v : { value: v, label: labeler(v) };
    return html`<option value="${o.value}" ${attr("selected", String(o.value) === String(value ?? ""))}>${o.label}</option>`;
  });
}

// ── Application picker (cached per page load) ───────────────────────────────
let appCache = null;
export async function loadApplicationChoices(force = false) {
  if (!force && appCache && Date.now() - appCache.at < 60000) return appCache.items;
  const res = await api.get("/applications", { page_size: 100, sort: "updated" });
  appCache = { at: Date.now(), items: res.items || [] };
  return appCache.items;
}

// ── Interview modal ─────────────────────────────────────────────────────────
/**
 * Create or edit an interview. Resolves with the saved row, or undefined when cancelled.
 * openInterviewModal({ interview?, applicationId? })
 */
export function openInterviewModal({ interview = null, applicationId = null } = {}) {
  const editing = !!interview?.id;
  const iv = interview || {};
  const view = {
    state: { apps: null, appsError: null, saving: false, error: "" },
    async init(v) {
      if (applicationId || editing) return;
      try { v.set({ apps: await loadApplicationChoices() }); } catch (err) { v.set({ appsError: err.message }); }
    },
    render: (s) => html`<form data-submit="save" class="stack" novalidate>
      ${!applicationId && !editing ? html`<label class="field"><span class="field-label">Application<i class="req">*</i></span>
        ${s.apps
          ? s.apps.length
            ? html`<select name="application_id" required><option value="">Select an application…</option>${s.apps.map((a) => html`<option value="${a.id}">${appCompany(a)} — ${appTitle(a)} (${statusLabel(a.status)})</option>`)}</select>`
            : html`<p class="muted small">You have no applications yet. Log one from the tracker first.</p>`
          : s.appsError ? html`<p class="danger small">${s.appsError}</p>` : html`<p class="muted small">Loading applications…</p>`}
      </label>` : ""}
      <div class="form-grid">
        <label class="field"><span class="field-label">Round<i class="req">*</i></span><input name="round_name" required maxlength="120" value="${iv.round_name || ""}" placeholder="e.g. Technical screen" /></label>
        <label class="field"><span class="field-label">Type</span><select name="interview_type">${options(INTERVIEW_TYPES, iv.interview_type || "video", titleCase)}</select></label>
        <label class="field"><span class="field-label">Date &amp; time<i class="req">*</i></span><input type="datetime-local" name="scheduled_at" required value="${toLocalInput(iv.scheduled_at)}" /></label>
        <label class="field"><span class="field-label">Duration (minutes)</span><input type="number" name="duration_minutes" min="5" max="600" step="5" data-type="number" value="${iv.duration_minutes ?? 60}" /></label>
        <label class="field full"><span class="field-label">Location or meeting link</span><input name="location" maxlength="500" value="${iv.location || ""}" placeholder="https://meet… or office address" /></label>
        <label class="field full"><span class="field-label">Interviewers</span><input name="interviewers" maxlength="500" value="${iv.interviewers || ""}" placeholder="Names and roles" /></label>
        <label class="field full"><span class="field-label">Preparation notes</span><textarea name="preparation_notes" rows="4" placeholder="Topics to review, questions to ask…">${iv.preparation_notes || ""}</textarea></label>
        ${editing ? html`
          <label class="field"><span class="field-label">Outcome</span><select name="outcome">${options(INTERVIEW_OUTCOMES, iv.outcome || "pending", titleCase)}</select></label>
          <span></span>
          <label class="field full"><span class="field-label">Feedback / debrief</span><textarea name="feedback" rows="3" placeholder="How it went, follow-ups">${iv.feedback || ""}</textarea></label>` : ""}
      </div>
      ${s.error ? html`<p class="field-error" role="alert">${s.error}</p>` : ""}
      <footer class="modal-foot">
        <button type="button" class="btn btn-ghost" data-action="cancel">Cancel</button>
        <button type="submit" class="${cx("btn btn-primary", s.saving && "loading")}">${editing ? "Save interview" : "Schedule interview"}</button>
      </footer>
    </form>`,
    actions: {
      cancel(e, el, v) { v.close(undefined); },
      async save(e, form, data, v) {
        const appId = applicationId || iv.application_id || data.application_id;
        if (!appId) return v.set({ error: "Choose the application this interview belongs to." });
        if (!data.round_name?.trim()) return v.set({ error: "Give the round a name." });
        const scheduled = fromLocalInput(data.scheduled_at);
        if (!scheduled) return v.set({ error: "Pick a date and time." });
        const body = {
          round_name: data.round_name.trim(),
          interview_type: data.interview_type,
          scheduled_at: scheduled,
          duration_minutes: data.duration_minutes ?? 60,
          location: data.location || "",
          interviewers: data.interviewers || "",
          preparation_notes: data.preparation_notes || "",
        };
        if (editing) { body.outcome = data.outcome; body.feedback = data.feedback || ""; }
        v.set({ saving: true, error: "" });
        try {
          const row = editing ? await api.put(`/interviews/${iv.id}`, body) : await api.post("/interviews", { application_id: appId, ...body });
          toast(editing ? "Interview updated" : "Interview scheduled", "success");
          v.close(row || true);
        } catch (err) {
          v.set({ saving: false, error: validationText(err) });
        }
      },
    },
  };
  return openModal({ title: editing ? "Edit interview" : "Schedule interview", subtitle: editing && iv.application ? `${iv.application.company || ""} · ${iv.application.role_title || ""}` : "", size: "md", view });
}

// ── Offer modal ─────────────────────────────────────────────────────────────
export function openOfferModal({ offer = null, applicationId = null } = {}) {
  const editing = !!offer?.id;
  const of = offer || {};
  const view = {
    state: { apps: null, appsError: null, saving: false, error: "" },
    async init(v) {
      if (applicationId || editing) return;
      try { v.set({ apps: await loadApplicationChoices() }); } catch (err) { v.set({ appsError: err.message }); }
    },
    render: (s) => html`<form data-submit="save" class="stack" novalidate>
      ${!applicationId && !editing ? html`<label class="field"><span class="field-label">Application<i class="req">*</i></span>
        ${s.apps
          ? s.apps.length
            ? html`<select name="application_id" required><option value="">Select an application…</option>${s.apps.map((a) => html`<option value="${a.id}">${appCompany(a)} — ${appTitle(a)} (${statusLabel(a.status)})</option>`)}</select>`
            : html`<p class="muted small">You have no applications yet.</p>`
          : s.appsError ? html`<p class="danger small">${s.appsError}</p>` : html`<p class="muted small">Loading applications…</p>`}
      </label>` : ""}
      <div class="form-grid-3">
        <label class="field"><span class="field-label">Base salary</span><input type="number" name="base_salary" min="0" step="1000" data-type="number" value="${of.base_salary ?? ""}" placeholder="120000" /></label>
        <label class="field"><span class="field-label">Currency</span><input name="currency" maxlength="3" value="${of.currency || "USD"}" style="text-transform:uppercase" /></label>
        <label class="field"><span class="field-label">Period</span><select name="salary_period">${options(["year", "month", "hour"], of.salary_period || "year", (v) => `Per ${v}`)}</select></label>
      </div>
      <div class="form-grid">
        <label class="field"><span class="field-label">Bonus</span><input name="bonus" maxlength="200" value="${of.bonus || ""}" placeholder="e.g. 10% target" /></label>
        <label class="field"><span class="field-label">Equity</span><input name="equity" maxlength="200" value="${of.equity || ""}" placeholder="e.g. 0.1% over 4 years" /></label>
        <label class="field"><span class="field-label">Start date</span><input type="date" name="start_date" data-type="nullable" value="${of.start_date || ""}" /></label>
        <label class="field"><span class="field-label">Decision deadline</span><input type="date" name="decision_deadline" data-type="nullable" value="${of.decision_deadline || ""}" /></label>
        <label class="field full"><span class="field-label">Benefits</span><input name="benefits" maxlength="500" value="${of.benefits || ""}" placeholder="Health, PTO, remote stipend…" /></label>
        <label class="field"><span class="field-label">Status</span><select name="status">${options(OFFER_STATUSES, of.status || "received", titleCase)}</select></label>
        <span></span>
        <label class="field full"><span class="field-label">Notes</span><textarea name="notes" rows="3">${of.notes || ""}</textarea></label>
      </div>
      ${s.error ? html`<p class="field-error" role="alert">${s.error}</p>` : ""}
      <footer class="modal-foot">
        <button type="button" class="btn btn-ghost" data-action="cancel">Cancel</button>
        <button type="submit" class="${cx("btn btn-primary", s.saving && "loading")}">${editing ? "Save offer" : "Record offer"}</button>
      </footer>
    </form>`,
    actions: {
      cancel(e, el, v) { v.close(undefined); },
      async save(e, form, data, v) {
        const appId = applicationId || of.application_id || data.application_id;
        if (!appId) return v.set({ error: "Choose the application this offer belongs to." });
        const body = { ...data, currency: (data.currency || "USD").toUpperCase().slice(0, 3) };
        delete body.application_id;
        v.set({ saving: true, error: "" });
        try {
          const row = editing ? await api.put(`/offers/${of.id}`, body) : await api.post("/offers", { application_id: appId, ...body });
          toast(editing ? "Offer updated" : "Offer recorded", "success");
          v.close(row || true);
        } catch (err) {
          v.set({ saving: false, error: validationText(err) });
        }
      },
    },
  };
  return openModal({ title: editing ? "Edit offer" : "Record an offer", size: "md", view });
}

export function downloadIcs(id) {
  return api.download(`/interviews/${id}/ics`, null, "interview.ics").catch((err) => notifyError(err, "Couldn't download the calendar file"));
}

export function isUrl(s) {
  return /^https?:\/\//i.test(String(s || "").trim());
}

export function offerComp(o) {
  const base = Number(o?.base_salary) || 0;
  const per = o?.salary_period === "hour" ? 2080 : o?.salary_period === "month" ? 12 : 1;
  return base * per;
}

export function daysUntil(date) {
  if (!date) return null;
  const d = new Date(`${String(date).slice(0, 10)}T23:59:59`);
  if (Number.isNaN(d.getTime())) return null;
  return Math.ceil((d.getTime() - Date.now()) / 86400000);
}

export function deadlineLabel(date) {
  const n = daysUntil(date);
  if (n === null) return html`<span class="faint">—</span>`;
  const tone = n < 0 ? "faint" : n <= 2 ? "danger" : n <= 7 ? "warning" : "";
  const rel = n < 0 ? "passed" : n === 0 ? "today" : n === 1 ? "tomorrow" : `in ${n} days`;
  return html`<span class="${cx("ops-deadline", tone)}">${fmtDate(date)} <small>(${rel})</small></span>`;
}
