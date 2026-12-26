// Application Detail — full packet handoff, answers editor, verification, timeline, interviews & offers.
import { api } from "../../lib/api.js";
import { attr, cx, html } from "../../lib/dom.js";
import { fmtDate, fmtDateTime, fromLocalInput, money, statusLabel, timeAgo, titleCase, toLocalInput } from "../../lib/format.js";
import { confirmDialog, copyText, notifyError, openModal, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import { badge, companyLogo, emptyState, errorState, loading, panel, priorityBadge, scoreRing, statusBadge } from "../../components/widgets.js";
import { refreshCounts } from "../../main.js";
import {
  APPLICATION_STATUSES,
  SUBMISSION_METHODS,
  appCompany,
  appTitle,
  deadlineLabel,
  downloadIcs,
  isUrl,
  issueList,
  openInterviewModal,
  openOfferModal,
  options,
  timeCell,
  validationText,
  withBusy,
} from "../_ops.js";

function normalizeApiPath(url) {
  const s = String(url || "");
  return s.startsWith("/api/") ? s.slice(4) : s;
}

function openMarkSubmittedModal(app) {
  return openModal({
    title: "Mark as submitted",
    subtitle: `${appCompany(app)} · ${appTitle(app)}`,
    size: "sm",
    view: {
      state: { saving: false, error: "" },
      render: (s) => html`<form data-submit="save" class="stack" novalidate>
        <label class="field">
          <span class="field-label">Submitted at</span>
          <input type="datetime-local" name="submitted_at" value="${new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16)}" />
        </label>
        <label class="field">
          <span class="field-label">External reference / confirmation</span>
          <input name="external_ref" maxlength="200" value="${app.external_ref || ""}" placeholder="Optional tracking ID" />
        </label>
        ${s.error ? html`<p class="field-error" role="alert">${s.error}</p>` : ""}
        <footer class="modal-foot">
          <button type="button" class="btn btn-ghost" data-action="cancel">Cancel</button>
          <button type="submit" class="${cx("btn btn-primary", s.saving && "loading")}">${icon("checkCircle", { size: 15 })} Confirm submitted</button>
        </footer>
      </form>`,
      actions: {
        cancel: (e, el, v) => v.close(null),
        async save(e, form, data, v) {
          v.set({ saving: true, error: "" });
          try {
            const payload = {};
            const iso = fromLocalInput(data.submitted_at);
            if (iso) payload.submitted_at = iso;
            if (data.external_ref?.trim()) payload.external_ref = data.external_ref.trim();
            const updated = await api.post(`/applications/${app.id}/mark-submitted`, payload);
            v.close(updated || true);
          } catch (err) {
            v.set({ saving: false, error: validationText(err) });
          }
        },
      },
    },
  });
}

function eventTone(type) {
  if (type === "submission" || type === "offer") return "success";
  if (type === "interview" || type === "status_change") return "accent";
  return "";
}

export default function applicationDetailPage({ params, navigate }) {
  const id = params.id;
  return {
    state: {
      loading: true,
      error: null,
      app: null,
      resumes: [],
      coverLetters: [],
      draftAnswers: [],
      answersDirty: false,
      scrolledHash: false,
      savingMeta: false,
      savingAnswers: false,
      noteBusy: false,
    },

    async init(view) {
      await this.load(view);
    },

    afterRender(view) {
      if (!view.state.loading && !view.state.scrolledHash && location.hash) {
        view.state.scrolledHash = true;
        const target = view.el.querySelector(location.hash);
        target?.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    },

    async load(view) {
      view.set({ loading: !view.state.app, error: null });
      try {
        const [app, resumesRes, clRes] = await Promise.all([
          api.get(`/applications/${id}`),
          api.get("/resumes").catch(() => ({ items: [] })),
          api.get("/cover-letters").catch(() => ({ items: [] })),
        ]);
        const answers = Array.isArray(app.answers) ? app.answers.map((a) => ({
          question: a.question || "",
          answer: a.answer || "",
          verified: !!a.verified,
          source: a.source || "manual",
        })) : [];
        view.set({
          loading: false,
          app,
          resumes: resumesRes.items || [],
          coverLetters: clRes.items || [],
          draftAnswers: answers,
          answersDirty: false,
        });
      } catch (err) {
        view.set({ loading: false, error: err });
      }
    },

    render(s) {
      if (s.loading) return loading("Loading application dossier");
      if (s.error) return errorState(s.error);
      const app = s.app;
      if (!app) return emptyState({ iconName: "alert", title: "Application not found" });

      const issues = app.verification_issues || [];
      const hasIssues = issues.length > 0;
      const packet = app.packet || {};
      const applyUrl = packet.apply_url || app.job?.apply_url || app.job?.url || app.job_url;
      const profileFields = Object.entries(packet.profile_fields || {}).filter(([, val]) => val !== null && val !== undefined && val !== "");
      const method = SUBMISSION_METHODS[app.submission_method] || { label: titleCase(app.submission_method || "handoff"), icon: "user" };
      const events = app.events || [];
      const interviews = app.interviews || [];
      const offers = app.offers || [];

      return html`<div>
        <a class="app-back" href="/app/tracker">${icon("chevronLeft", { size: 14 })} Back to tracker</a>

        <header class="app-hero">
          <div class="app-hero-main">
            ${companyLogo(appCompany(app), app.job?.company_logo, 52)}
            <div class="grow">
              <div class="row row-wrap mb-2">
                ${statusBadge(app.status)}
                ${badge(titleCase(app.mode || "manual"), app.mode === "auto" ? "warning" : "neutral")}
                ${badge(html`${icon(method.icon, { size: 12 })} ${method.label}`, "outline")}
                ${priorityBadge(app.priority)}
              </div>
              <h1>${appTitle(app)}</h1>
              <div class="app-hero-meta">
                <span>${icon("building", { size: 14 })} ${appCompany(app)}</span>
                ${app.job?.location ? html`<span>${icon("map", { size: 14 })} ${app.job.location}</span>` : ""}
                ${app.submitted_at ? html`<span>${icon("send", { size: 14 })} Submitted ${fmtDateTime(app.submitted_at)}</span>` : ""}
                ${app.external_ref ? html`<span class="mono">REF: ${app.external_ref}</span>` : ""}
                ${app.user_job_id ? html`<a class="link" href="/app/jobs/${app.user_job_id}">View discovered job</a>` : ""}
                ${applyUrl ? html`<a class="link" href="${applyUrl}" target="_blank" rel="noopener noreferrer">Open posting ${icon("external", { size: 12 })}</a>` : ""}
              </div>
            </div>
            ${app.match_score !== null && app.match_score !== undefined ? scoreRing(app.match_score, 68) : ""}
          </div>

          <div class="app-hero-actions">
            ${["draft", "pending_approval"].includes(app.status) ? html`
              <button type="button" class="btn btn-primary" data-action="approve" ${attr("disabled", hasIssues)} title="${hasIssues ? "Resolve verification issues first" : "Approve for submission"}">
                ${icon("check", { size: 15 })} Approve
              </button>
              <button type="button" class="btn btn-secondary" data-action="recheck">${icon("refresh", { size: 15 })} Recheck</button>
              <button type="button" class="btn btn-danger" data-action="reject">${icon("x", { size: 15 })} Reject</button>
            ` : app.status === "needs_manual_action" ? html`
              <button type="button" class="btn btn-success" data-action="markSubmitted">${icon("checkCircle", { size: 15 })} Mark submitted</button>
              <button type="button" class="btn btn-secondary" data-action="recheck">${icon("refresh", { size: 15 })} Recheck</button>
              <button type="button" class="btn btn-ghost danger" data-action="reject">${icon("x", { size: 15 })} Reject</button>
            ` : app.status === "approved" ? html`
              <button type="button" class="btn btn-success" data-action="markSubmitted">${icon("checkCircle", { size: 15 })} Mark submitted</button>
              <button type="button" class="btn btn-secondary" data-action="recheck">${icon("refresh", { size: 15 })} Recheck</button>
              <button type="button" class="btn btn-ghost danger" data-action="reject">${icon("x", { size: 15 })} Withdraw</button>
            ` : app.status === "failed" ? html`
              ${!hasIssues ? html`<button type="button" class="btn btn-primary" data-action="approve">${icon("refresh", { size: 15 })} Retry submit</button>` : ""}
              <button type="button" class="btn btn-success" data-action="markSubmitted">${icon("checkCircle", { size: 15 })} Mark submitted</button>
              <button type="button" class="btn btn-secondary" data-action="recheck">${icon("refresh", { size: 15 })} Recheck</button>
            ` : html`
              <select class="app-status-select" aria-label="Change application status" data-change="changeStatus">
                ${options(APPLICATION_STATUSES, app.status)}
              </select>
              <button type="button" class="btn btn-secondary" data-action="addInterview">${icon("calendar", { size: 15 })} Interview</button>
              <button type="button" class="btn btn-secondary" data-action="addOffer">${icon("award", { size: 15 })} Offer</button>
            `}
            <button type="button" class="icon-btn" data-action="remove" title="Delete application" aria-label="Delete application">${icon("trash", { size: 16 })}</button>
          </div>
        </header>

        ${app.last_error ? html`<div class="queue-error mb-4" role="alert">${icon("alert", { size: 15 })} <span>Last error: ${app.last_error}</span></div>` : ""}

        ${hasIssues ? html`<section class="panel mb-4">
          <header class="panel-head">
            <div><span class="designation">VERIFICATION GATE</span><h3>${issues.length} issue${issues.length === 1 ? "" : "s"} blocking automated approval</h3></div>
            <div class="panel-actions"><button type="button" class="btn btn-secondary btn-sm" data-action="recheck">${icon("refresh", { size: 14 })} Recheck gate</button></div>
          </header>
          <div class="panel-body">${issueList(issues, app)}</div>
        </section>` : ""}

        <div class="split">
          <div class="stack">
            <!-- Packet panel -->
            <div id="packet">
              ${panel({
                code: "PKT-01 · HANDOFF",
                title: "Application Packet",
                actions: applyUrl
                  ? html`<a class="btn btn-primary btn-sm" href="${applyUrl}" target="_blank" rel="noopener noreferrer">${icon("external", { size: 14 })} Open employer form</a>`
                  : "",
                body: html`<div class="stack">
                  ${packet.instructions?.length ? html`<div>
                    <div class="designation mb-2">Handoff checklist</div>
                    <ol class="packet-instructions">${packet.instructions.map((step) => html`<li>${step}</li>`)}</ol>
                  </div>` : ""}

                  <div>
                    <div class="row-between mb-2">
                      <span class="designation">Candidate fields</span>
                      ${profileFields.length ? html`<button type="button" class="btn btn-ghost btn-xs" data-action="copyAllFields">${icon("copy", { size: 12 })} Copy all</button>` : ""}
                    </div>
                    ${profileFields.length
                      ? html`<div class="packet-grid">
                        ${profileFields.map(([k, v]) => html`<div class="packet-field" data-key="pf-${k}">
                          <div class="packet-field-body">
                            <div class="packet-field-label">${titleCase(k)}</div>
                            <div class="packet-field-val">${typeof v === "object" ? JSON.stringify(v) : String(v)}</div>
                          </div>
                          <button type="button" class="icon-btn sm" data-action="copyValue" data-label="${titleCase(k)}" data-value="${typeof v === "object" ? JSON.stringify(v) : String(v)}" aria-label="Copy ${titleCase(k)}" title="Copy">${icon("copy", { size: 14 })}</button>
                        </div>`)}
                      </div>`
                      : html`<p class="muted small">No profile fields attached yet. Complete and verify your <a class="link" href="/app/profile">candidate profile</a>.</p>`}
                  </div>

                  ${packet.cover_letter?.body ? html`<div>
                    <div class="row-between mb-2">
                      <span class="designation">Cover letter copy</span>
                      <button type="button" class="btn btn-secondary btn-xs" data-action="copyValue" data-label="Cover letter" data-value="${packet.cover_letter.body}">${icon("copy", { size: 12 })} Copy letter</button>
                    </div>
                    <div class="packet-cover-body">${packet.cover_letter.body}</div>
                  </div>` : ""}
                </div>`,
              })}
            </div>

            <!-- Documents panel -->
            <div id="documents">
              ${panel({
                code: "DOC-02 · ATTACHMENTS",
                title: "Resume & Cover Letter",
                body: html`<div class="stack">
                  <div class="doc-slot">
                    <div class="grow">
                      <div class="field-label mb-2">Attached resume</div>
                      <select aria-label="Select resume" data-change="assignResume">
                        <option value="">No resume attached</option>
                        ${s.resumes.map((r) => html`<option value="${r.id}" ${attr("selected", r.id === app.resume_id)}>${r.title}${r.is_default ? " (default)" : ""}${r.ats_score != null ? ` · ATS ${r.ats_score}` : ""}</option>`)}
                      </select>
                    </div>
                    <div class="row">
                      ${app.resume_id ? html`
                        <a class="btn btn-secondary btn-sm" href="/app/resumes/${app.resume_id}">${icon("edit", { size: 14 })} Edit</a>
                        <button type="button" class="btn btn-secondary btn-sm" data-action="downloadResume">${icon("download", { size: 14 })} PDF</button>
                      ` : html`<a class="btn btn-ghost btn-sm" href="/app/resumes">Create resume</a>`}
                    </div>
                  </div>

                  <div class="doc-slot">
                    <div class="grow">
                      <div class="field-label mb-2">Cover letter ${app.cover_letter ? statusBadge(app.cover_letter.status) : ""}</div>
                      <select aria-label="Select cover letter" data-change="assignCoverLetter">
                        <option value="">No cover letter attached</option>
                        ${s.coverLetters.map((cl) => html`<option value="${cl.id}" ${attr("selected", cl.id === app.cover_letter_id)}>${cl.title} (${statusLabel(cl.status)})</option>`)}
                      </select>
                    </div>
                    <div class="row">
                      ${app.cover_letter_id
                        ? html`<a class="btn btn-secondary btn-sm" href="/app/cover-letters/${app.cover_letter_id}">${icon("edit", { size: 14 })} Open</a>`
                        : html`<a class="btn btn-ghost btn-sm" href="/app/cover-letters">Draft letter</a>`}
                    </div>
                  </div>

                  <div class="form-grid-3">
                    <label class="field">
                      <span class="field-label">Submission method</span>
                      <select data-change="patchField" name="submission_method">
                        ${options(["handoff", "email", "webhook"], app.submission_method || "handoff", titleCase)}
                      </select>
                    </label>
                    <label class="field">
                      <span class="field-label">Priority</span>
                      <select data-change="patchField" name="priority">
                        ${options(["low", "normal", "high", "urgent"], app.priority || "normal", titleCase)}
                      </select>
                    </label>
                    <label class="field">
                      <span class="field-label">Salary expectation</span>
                      <input name="salary_expectation" value="${app.salary_expectation || ""}" placeholder="e.g. $160k" data-change="patchField" />
                    </label>
                  </div>
                </div>`,
              })}
            </div>

            <!-- Answers editor -->
            <div id="answers">
              ${panel({
                code: "ANS-03 · QUESTIONS",
                title: "Application Answers",
                actions: html`
                  <button type="button" class="btn btn-ghost btn-sm" data-action="addAnswer">${icon("plus", { size: 14 })} Add answer</button>
                  <button type="button" class="${cx("btn btn-primary btn-sm", s.savingAnswers && "loading")}" data-action="saveAnswers" ${attr("disabled", !s.answersDirty && !s.savingAnswers)}>
                    ${icon("check", { size: 14 })} ${s.answersDirty ? "Save answers" : "Saved"}
                  </button>
                `,
                body: s.draftAnswers.length === 0
                  ? emptyState({
                      iconName: "library",
                      title: "No screening answers mapped",
                      message: "Add custom questions for this employer or maintain reusable answers in your library.",
                      action: html`<button type="button" class="btn btn-secondary" data-action="addAnswer">${icon("plus", { size: 14 })} Add question</button>
                        <a class="btn btn-ghost" href="/app/answers">Answer library</a>`,
                    })
                  : html`<div class="stack-sm">
                    ${s.draftAnswers.map((ans, idx) => html`<div class="${cx("answer-item", !ans.answer?.trim() ? "missing" : !ans.verified && "unverified")}" data-key="ans-${idx}">
                      <div class="answer-item-head">
                        <span class="row">
                          ${badge(ans.source || "manual", "outline")}
                          <span class="${cx("verify-flag", ans.verified ? "verified" : "unverified")}">${icon(ans.verified ? "checkCircle" : "alert", { size: 11 })} ${ans.verified ? "Verified" : "Unverified"}</span>
                        </span>
                        <span class="row">
                          <label class="check-row small">
                            <input type="checkbox" data-change="toggleAnswerVerified" data-idx="${idx}" ${attr("checked", !!ans.verified)} />
                            <span>Mark verified</span>
                          </label>
                          ${ans.answer ? html`<button type="button" class="icon-btn sm" data-action="copyValue" data-label="Answer" data-value="${ans.answer}" title="Copy answer" aria-label="Copy answer">${icon("copy", { size: 13 })}</button>` : ""}
                          <button type="button" class="icon-btn sm danger" data-action="removeAnswer" data-idx="${idx}" title="Remove question" aria-label="Remove question">${icon("trash", { size: 13 })}</button>
                        </span>
                      </div>
                      <label class="field">
                        <span class="field-label sr-only">Question ${idx + 1}</span>
                        <input value="${ans.question}" placeholder="Screening question" data-input="editAnswer" data-debounce="120" data-idx="${idx}" data-field="question" />
                      </label>
                      <label class="field">
                        <span class="field-label sr-only">Answer ${idx + 1}</span>
                        <textarea rows="2" placeholder="Type your honest, verified answer…" data-input="editAnswer" data-debounce="120" data-idx="${idx}" data-field="answer">${ans.answer}</textarea>
                      </label>
                    </div>`)}
                    ${s.answersDirty ? html`<div class="row-end"><button type="button" class="btn btn-primary btn-sm" data-action="saveAnswers">Save answers &amp; keep changes</button></div>` : ""}
                  </div>`,
              })}
            </div>
          </div>

          <aside class="stack sticky">
            <!-- Next action & notes -->
            ${panel({
              code: "CTL-04 · TRACKING",
              title: "Next Action & Notes",
              body: html`<form data-submit="saveMeta" class="stack-sm">
                <label class="field">
                  <span class="field-label">Next action</span>
                  <input name="next_action" value="${app.next_action || ""}" placeholder="e.g. Follow up with recruiter" />
                </label>
                <label class="field">
                  <span class="field-label">Due date</span>
                  <input type="datetime-local" name="next_action_at" value="${toLocalInput(app.next_action_at)}" />
                </label>
                <label class="field">
                  <span class="field-label">External reference</span>
                  <input name="external_ref" value="${app.external_ref || ""}" placeholder="Portal confirmation #" />
                </label>
                <label class="field">
                  <span class="field-label">Private notes</span>
                  <textarea name="notes" rows="4" placeholder="Context, referrals, compensation notes…">${app.notes || ""}</textarea>
                </label>
                <div class="row-end">
                  <button type="submit" class="${cx("btn btn-primary btn-sm", s.savingMeta && "loading")}">${icon("check", { size: 14 })} Save details</button>
                </div>
              </form>`,
            })}

            <!-- Interviews sub-panel -->
            ${panel({
              code: "INT-05",
              title: `Interviews (${interviews.length})`,
              actions: html`<button type="button" class="btn btn-secondary btn-xs" data-action="addInterview">${icon("plus", { size: 13 })} Add</button>`,
              body: interviews.length === 0
                ? html`<p class="muted small">No interviews scheduled yet.</p>`
                : html`<div class="subpanel-list">${interviews.map((iv) => html`<div class="subpanel-item" data-key="iv-${iv.id}">
                  <div class="row-between">
                    <b class="small">${iv.round_name}</b>
                    ${statusBadge(iv.outcome || "pending")}
                  </div>
                  <div class="tiny mono muted">${fmtDateTime(iv.scheduled_at)} · ${iv.duration_minutes || 60}m · ${titleCase(iv.interview_type || "video")}</div>
                  ${iv.location ? html`<div class="tiny">${isUrl(iv.location) ? html`<a class="link" href="${iv.location}" target="_blank" rel="noopener noreferrer">Join link ${icon("external", { size: 11 })}</a>` : iv.location}</div>` : ""}
                  <div class="row-end">
                    <button type="button" class="icon-btn sm" data-action="icsInterview" data-id="${iv.id}" title="Download .ics" aria-label="Download calendar file">${icon("calendar", { size: 13 })}</button>
                    <button type="button" class="icon-btn sm" data-action="editInterview" data-id="${iv.id}" title="Edit interview" aria-label="Edit interview">${icon("edit", { size: 13 })}</button>
                    <button type="button" class="icon-btn sm danger" data-action="deleteInterview" data-id="${iv.id}" title="Delete interview" aria-label="Delete interview">${icon("trash", { size: 13 })}</button>
                  </div>
                </div>`)}</div>`,
            })}

            <!-- Offers sub-panel -->
            ${panel({
              code: "OFR-06",
              title: `Offers (${offers.length})`,
              actions: html`<button type="button" class="btn btn-secondary btn-xs" data-action="addOffer">${icon("plus", { size: 13 })} Add</button>`,
              body: offers.length === 0
                ? html`<p class="muted small">No offers recorded yet.</p>`
                : html`<div class="subpanel-list">${offers.map((of) => html`<div class="subpanel-item" data-key="of-${of.id}">
                  <div class="row-between">
                    <b class="mono">${of.base_salary ? `${money(of.base_salary, of.currency || "USD", false)}/${of.salary_period || "yr"}` : "Compensation TBD"}</b>
                    ${statusBadge(of.status || "received")}
                  </div>
                  <div class="tiny muted">${[of.bonus && `Bonus: ${of.bonus}`, of.equity && `Equity: ${of.equity}`].filter(Boolean).join(" · ") || "No bonus/equity listed"}</div>
                  ${of.decision_deadline ? html`<div class="tiny">Deadline: ${deadlineLabel(of.decision_deadline)}</div>` : ""}
                  <div class="row-end">
                    <button type="button" class="icon-btn sm" data-action="editOffer" data-id="${of.id}" title="Edit offer" aria-label="Edit offer">${icon("edit", { size: 13 })}</button>
                    <button type="button" class="icon-btn sm danger" data-action="deleteOffer" data-id="${of.id}" title="Delete offer" aria-label="Delete offer">${icon("trash", { size: 13 })}</button>
                  </div>
                </div>`)}</div>`,
            })}

            <!-- Timeline & note composer -->
            ${panel({
              code: "LOG-07",
              title: "Timeline",
              body: html`<div class="stack">
                <form data-submit="addNote" class="stack-sm">
                  <textarea name="message" rows="2" required placeholder="Log a recruiter email, call summary, or follow-up note…"></textarea>
                  <div class="row-end"><button type="submit" class="${cx("btn btn-secondary btn-sm", s.noteBusy && "loading")}">${icon("plus", { size: 13 })} Add note</button></div>
                </form>
                ${events.length === 0 ? html`<p class="muted small">No events recorded yet.</p>` : html`<div class="timeline">
                  ${events.map((ev) => html`<div class="${cx("timeline-item", eventTone(ev.event_type))}" data-key="ev-${ev.id}">
                    <div>${ev.message || `${titleCase(ev.event_type)}${ev.to_status ? ` → ${statusLabel(ev.to_status)}` : ""}`}</div>
                    <div class="timeline-meta">${timeCell(ev.created_at)} · ${ev.actor || "system"} · ${titleCase(ev.event_type)}</div>
                  </div>`)}
                </div>`}
              </div>`,
            })}
          </aside>
        </div>
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.load(v),
      copyValue: (e, el) => copyText(el.dataset.value || "", `${el.dataset.label || "Value"} copied`),
      copyAllFields(e, el, v) {
        const pf = v.state.app?.packet?.profile_fields || {};
        const text = Object.entries(pf)
          .filter(([, val]) => val !== null && val !== undefined && val !== "")
          .map(([k, val]) => `${titleCase(k)}: ${typeof val === "object" ? JSON.stringify(val) : val}`)
          .join("\n");
        copyText(text, "All profile fields copied");
      },
      downloadResume(e, el, v) {
        const dl = v.state.app?.packet?.resume?.download_url;
        const path = dl ? normalizeApiPath(dl) : `/resumes/${v.state.app.resume_id}/export?format=pdf`;
        api.download(path, null, "resume.pdf").catch((err) => notifyError(err, "Could not download resume"));
      },
      async approve(e, el, v) {
        await withBusy(el, async () => {
          try {
            await api.post(`/applications/${id}/approve`);
            toast("Application approved", "success");
            await v.load(v);
            refreshCounts();
          } catch (err) {
            notifyError(err, "Approval blocked");
          }
        });
      },
      async reject(e, el, v) {
        const ok = await confirmDialog({
          title: "Withdraw this application?",
          message: "It will be marked withdrawn and removed from the active queue.",
          confirmLabel: "Withdraw",
          danger: true,
        });
        if (!ok) return;
        await withBusy(el, async () => {
          try {
            await api.post(`/applications/${id}/reject`);
            toast("Application withdrawn", "info");
            await v.load(v);
            refreshCounts();
          } catch (err) {
            notifyError(err, "Could not withdraw application");
          }
        });
      },
      async recheck(e, el, v) {
        await withBusy(el, async () => {
          try {
            const res = await api.post(`/applications/${id}/recheck`);
            const n = res?.verification_issues?.length || 0;
            toast(n ? `${n} issue${n === 1 ? "" : "s"} remaining` : "Verification passed", n ? "warning" : "success");
            await v.load(v);
            refreshCounts();
          } catch (err) {
            notifyError(err, "Recheck failed");
          }
        });
      },
      async markSubmitted(e, el, v) {
        const done = await openMarkSubmittedModal(v.state.app);
        if (done) {
          toast("Marked as submitted", "success");
          await v.load(v);
          refreshCounts();
        }
      },
      async changeStatus(e, el, v) {
        try {
          await api.patch(`/applications/${id}`, { status: el.value });
          toast(`Status updated to ${statusLabel(el.value)}`, "success");
          await v.load(v);
          refreshCounts();
        } catch (err) {
          notifyError(err, "Could not update status");
          await v.load(v);
        }
      },
      async assignResume(e, el, v) {
        try {
          await api.patch(`/applications/${id}`, { resume_id: el.value || null });
          toast("Resume updated", "success");
          await v.load(v);
        } catch (err) { notifyError(err); }
      },
      async assignCoverLetter(e, el, v) {
        try {
          await api.patch(`/applications/${id}`, { cover_letter_id: el.value || null });
          toast("Cover letter updated", "success");
          await v.load(v);
        } catch (err) { notifyError(err); }
      },
      async patchField(e, el, v) {
        try {
          await api.patch(`/applications/${id}`, { [el.name]: el.value });
          toast("Updated", "success", { timeout: 1800 });
          await v.load(v);
        } catch (err) { notifyError(err); }
      },
      addAnswer(e, el, v) {
        v.set({
          draftAnswers: [...v.state.draftAnswers, { question: "", answer: "", verified: false, source: "manual" }],
          answersDirty: true,
        });
      },
      removeAnswer(e, el, v) {
        const idx = Number(el.dataset.idx);
        v.set({
          draftAnswers: v.state.draftAnswers.filter((_, i) => i !== idx),
          answersDirty: true,
        });
      },
      editAnswer(e, el, v) {
        const idx = Number(el.dataset.idx);
        const field = el.dataset.field;
        const next = v.state.draftAnswers.map((a, i) => (i === idx ? { ...a, [field]: el.value } : a));
        v.set({ draftAnswers: next, answersDirty: true });
      },
      toggleAnswerVerified(e, el, v) {
        const idx = Number(el.dataset.idx);
        const next = v.state.draftAnswers.map((a, i) => (i === idx ? { ...a, verified: el.checked } : a));
        v.set({ draftAnswers: next, answersDirty: true });
      },
      async saveAnswers(e, el, v) {
        const cleaned = v.state.draftAnswers.filter((a) => a.question.trim() || a.answer.trim());
        v.set({ savingAnswers: true });
        try {
          await api.patch(`/applications/${id}`, { answers: cleaned });
          await api.post(`/applications/${id}/recheck`).catch(() => null);
          toast("Answers saved and rechecked", "success");
          await v.load(v);
          refreshCounts();
        } catch (err) {
          v.set({ savingAnswers: false });
          notifyError(err, "Could not save answers");
        }
      },
      async saveMeta(e, form, data, v) {
        v.set({ savingMeta: true });
        try {
          await api.patch(`/applications/${id}`, {
            next_action: data.next_action?.trim() || "",
            next_action_at: fromLocalInput(data.next_action_at),
            external_ref: data.external_ref?.trim() || "",
            notes: data.notes || "",
          });
          toast("Tracking details saved", "success");
          v.set({ savingMeta: false });
          await v.load(v);
        } catch (err) {
          v.set({ savingMeta: false });
          notifyError(err, "Could not save details");
        }
      },
      async addNote(e, form, data, v) {
        const msg = data.message?.trim();
        if (!msg) return;
        v.set({ noteBusy: true });
        try {
          await api.post(`/applications/${id}/events`, { message: msg });
          form.reset();
          v.set({ noteBusy: false });
          toast("Note added", "success");
          await v.load(v);
        } catch (err) {
          v.set({ noteBusy: false });
          notifyError(err, "Could not add note");
        }
      },
      async addInterview(e, el, v) {
        const saved = await openInterviewModal({ applicationId: id });
        if (saved) await v.load(v);
      },
      async editInterview(e, el, v) {
        const iv = (v.state.app?.interviews || []).find((x) => x.id === el.dataset.id);
        if (!iv) return;
        const saved = await openInterviewModal({ interview: iv, applicationId: id });
        if (saved) await v.load(v);
      },
      icsInterview: (e, el) => downloadIcs(el.dataset.id),
      async deleteInterview(e, el, v) {
        const ok = await confirmDialog({ title: "Delete interview?", message: "This removes the scheduled round.", confirmLabel: "Delete", danger: true });
        if (!ok) return;
        try { await api.del(`/interviews/${el.dataset.id}`); toast("Interview deleted", "success"); await v.load(v); } catch (err) { notifyError(err); }
      },
      async addOffer(e, el, v) {
        const saved = await openOfferModal({ applicationId: id });
        if (saved) await v.load(v);
      },
      async editOffer(e, el, v) {
        const of = (v.state.app?.offers || []).find((x) => x.id === el.dataset.id);
        if (!of) return;
        const saved = await openOfferModal({ offer: of, applicationId: id });
        if (saved) await v.load(v);
      },
      async deleteOffer(e, el, v) {
        const ok = await confirmDialog({ title: "Delete offer?", message: "This removes the recorded offer.", confirmLabel: "Delete", danger: true });
        if (!ok) return;
        try { await api.del(`/offers/${el.dataset.id}`); toast("Offer deleted", "success"); await v.load(v); } catch (err) { notifyError(err); }
      },
      async remove(e, el, v) {
        const ok = await confirmDialog({
          title: "Delete this application?",
          message: "All events, interviews, and offers attached to this application will be permanently deleted.",
          confirmLabel: "Delete permanently",
          danger: true,
        });
        if (!ok) return;
        try {
          await api.del(`/applications/${id}`);
          toast("Application deleted", "success");
          refreshCounts();
          navigate("/app/tracker", { replace: true });
        } catch (err) {
          notifyError(err, "Could not delete application");
        }
      },
    },
  };
}
