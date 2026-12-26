// Job Detail page (/app/jobs/:id).
import { api } from "../../lib/api.js";
import { cx, html, raw } from "../../lib/dom.js";
import { fmtDate, salaryRange, timeAgo, titleCase } from "../../lib/format.js";
import { notifyError, openModal, toast } from "../../lib/ui.js";
import { refreshCounts } from "../../main.js";
import { icon } from "../../components/icons.js";
import {
  chips, companyLogo, emptyState, errorState, hbars, loading,
  pageHeader, panel, priorityBadge, scoreRing, select, statusBadge, textarea,
} from "../../components/widgets.js";
import { errorCallout, listText, withBusy } from "../_kit.js";

function openTailorModal(userJob, resumes, navigate) {
  const modalView = {
    state: { error: null },
    render: (s) => html`<form data-submit="submit" class="stack">
      <p class="small muted" style="margin:0">Creates a tailored copy by reordering and filtering your existing bullets and skills for <strong>${userJob.job?.title}</strong>. Never invents employers, titles, or dates.</p>
      ${resumes.length
        ? select({
          label: "Base resume",
          name: "resume_id",
          value: (resumes.find((r) => r.is_default) || resumes[0]).id,
          options: resumes.map((r) => ({ value: r.id, label: `${r.title}${r.is_default ? " (default)" : ""}` })),
        })
        : html`<div class="callout callout-warning">${icon("alert", { size: 15 })}<div>Create a resume first in <a class="link" href="/app/resumes">Resume Builder</a>.</div></div>`}
      ${errorCallout(s.error)}
      <footer class="modal-foot">
        <button type="button" class="btn btn-ghost" data-action="cancel">Cancel</button>
        <button type="submit" class="btn btn-primary" ${resumes.length ? "" : "disabled"}>${icon("wand", { size: 15 })} Tailor resume</button>
      </footer>
    </form>`,
    actions: {
      cancel(e, el, v) { v.close(undefined); },
      async submit(e, form, data, v) {
        if (!data.resume_id) return;
        const btn = form.querySelector("button[type=submit]");
        await withBusy(btn, async () => {
          try {
            const res = await api.post(`/resumes/${data.resume_id}/tailor`, { job_id: userJob.id });
            toast("Tailored resume created.", "success");
            v.close(res);
            navigate(`/app/resumes/${res.id}`);
          } catch (err) {
            v.set({ error: err });
          }
        });
      },
    },
  };
  return openModal({ title: "Tailor Resume", size: "sm", view: modalView });
}

function openCoverLetterModal(userJob, resumes, navigate) {
  const modalView = {
    state: { error: null },
    render: (s) => html`<form data-submit="submit" class="stack">
      <div class="form-grid">
        ${select({ label: "Tone", name: "tone", value: "professional", options: ["professional", "warm", "confident", "concise"] })}
        ${select({ label: "Length", name: "length", value: "medium", options: ["short", "medium", "long"] })}
      </div>
      ${resumes.length ? select({
        label: "Resume context (optional)",
        name: "resume_id",
        value: (resumes.find((r) => r.is_default) || resumes[0])?.id || "",
        placeholder: "Use profile only",
        options: resumes.map((r) => ({ value: r.id, label: r.title })),
      }) : ""}
      ${textarea({ label: "Extra context (optional)", name: "extra_context", rows: 3, placeholder: "Highlight a specific project, referral, or motivation…" })}
      ${errorCallout(s.error)}
      <footer class="modal-foot">
        <button type="button" class="btn btn-ghost" data-action="cancel">Cancel</button>
        <button type="submit" class="btn btn-primary">${icon("wand", { size: 15 })} Generate draft</button>
      </footer>
    </form>`,
    actions: {
      cancel(e, el, v) { v.close(undefined); },
      async submit(e, form, data, v) {
        const btn = form.querySelector("button[type=submit]");
        await withBusy(btn, async () => {
          try {
            const payload = {
              job_id: userJob.job_id || userJob.job?.id || userJob.id,
              tone: data.tone,
              length: data.length,
              extra_context: data.extra_context || undefined,
              resume_id: data.resume_id || undefined,
            };
            const cl = await api.post("/cover-letters/generate", payload);
            toast("Cover letter draft generated.", "success");
            v.close(cl);
            navigate(`/app/cover-letters/${cl.id}`);
          } catch (err) {
            v.set({ error: err });
          }
        });
      },
    },
  };
  return openModal({ title: "Generate Cover Letter", subtitle: `${userJob.job?.title || ""} · ${userJob.job?.company || ""}`, size: "md", view: modalView });
}

export default function jobDetail({ params, navigate }) {
  const id = params.id;
  return {
    state: { item: null, loading: true, error: null },
    async init(view) {
      await view.actions.load(view);
    },
    render(s) {
      if (s.loading) return loading("Loading job dossier");
      if (s.error) return errorState(s.error, "reload");
      const uj = s.item;
      if (!uj) return emptyState({ iconName: "radar", title: "Job not found" });
      const j = uj.job || {};
      const sal = salaryRange(j.salary_min, j.salary_max, j.salary_currency);
      const breakdown = uj.match_breakdown || {};
      const bdItems = Object.entries(breakdown).map(([k, v]) => ({
        label: titleCase(k),
        value: Math.round(v || 0),
        tone: v >= 80 ? "success" : v >= 60 ? "" : "warning",
      }));
      const extUrl = j.apply_url || j.url;

      return html`
        <div class="mb-2">
          <a class="btn btn-ghost btn-xs" href="/app/discovery">${icon("chevronLeft", { size: 14 })} Back to discovery</a>
        </div>

        ${pageHeader({
          code: `JOB · ${(j.source_name || j.source || uj.discovered_via || "IMPORT").toUpperCase()}`,
          title: j.title || "Untitled role",
          actions: html`
            <button type="button" class="btn btn-secondary btn-sm" data-action="rematch">${icon("refresh", { size: 14 })} Rematch</button>
            <button type="button" class="${cx("btn btn-sm", uj.status === "saved" ? "btn-primary" : "btn-secondary")}" data-action="setStatus" data-status="${uj.status === "saved" ? "viewed" : "saved"}">${icon("bookmark", { size: 14 })} ${uj.status === "saved" ? "Saved" : "Save"}</button>
            ${uj.application_id
              ? html`<a class="btn btn-primary btn-sm" href="/app/applications/${uj.application_id}">${icon("queue", { size: 14 })} Open application</a>`
              : html`<button type="button" class="btn btn-primary btn-sm" data-action="prepareApp">${icon("send", { size: 14 })} Prepare application</button>`}
            ${extUrl ? html`<a class="btn btn-secondary btn-sm" href="${extUrl}" target="_blank" rel="noopener noreferrer" data-external>${icon("external", { size: 14 })} Original posting</a>` : ""}
          `,
        })}

        <div class="split">
          <div class="stack">
            <section class="panel">
              <div class="panel-body">
                <div class="job-detail-hero">
                  ${companyLogo(j.company, j.company_logo, 52)}
                  <div class="grow" style="min-width:0">
                    <div class="row row-wrap" style="gap:8px">
                      <strong style="font-size:16px">${j.company || "Unknown company"}</strong>
                      ${statusBadge(uj.status)}
                      ${priorityBadge(uj.priority)}
                      ${uj.category ? html`<span class="badge badge-outline">${uj.category}</span>` : ""}
                    </div>
                    <div class="job-detail-meta">
                      ${j.location ? html`<span>${icon("map", { size: 14 })} ${j.location}</span>` : ""}
                      ${j.remote_type && j.remote_type !== "unknown" ? html`<span>${icon("globe", { size: 14 })} ${titleCase(j.remote_type)}</span>` : ""}
                      ${j.employment_type ? html`<span>${icon("briefcase", { size: 14 })} ${titleCase(j.employment_type)}</span>` : ""}
                      ${j.seniority ? html`<span>${icon("layers", { size: 14 })} ${titleCase(j.seniority)}</span>` : ""}
                      ${sal ? html`<span>${icon("dollar", { size: 14 })} ${sal}</span>` : ""}
                      <span>${icon("calendar", { size: 14 })} Posted ${fmtDate(j.posted_at || uj.created_at)} (${timeAgo(j.posted_at || uj.created_at)})</span>
                    </div>
                    ${j.tags?.length ? html`<div class="mt-2">${chips(j.tags, { max: 12 })}</div>` : ""}
                  </div>
                </div>
              </div>
            </section>

            ${panel({
              code: "POSTING",
              title: "Full job description",
              body: j.description_html
                ? html`<div class="description">${raw(j.description_html)}</div>`
                : j.description
                  ? html`<div class="description" style="white-space:pre-wrap">${j.description}</div>`
                  : html`<p class="muted">No description was captured for this posting.</p>`,
            })}
          </div>

          <div class="stack sticky">
            ${panel({
              code: `MATCH · ${(uj.match_engine || "local").toUpperCase()}`,
              title: "Alignment score",
              actions: scoreRing(uj.match_score, 60),
              body: html`<div class="stack">
                ${uj.match_summary ? html`<p class="small text-2" style="margin:0">${uj.match_summary}</p>` : ""}
                ${bdItems.length ? hbars(bdItems, { total: 100 }) : html`<p class="small muted">Breakdown unavailable.</p>`}
                ${(uj.match_reasons || []).length ? html`<div>
                  <div class="designation mb-2">Matched signals</div>
                  <ul class="reason-list">${uj.match_reasons.map((r) => html`<li>${icon("check", { size: 14 })}<span>${r}</span></li>`)}</ul>
                </div>` : ""}
                ${(uj.match_gaps || []).length ? html`<div>
                  <div class="designation mb-2">Identified gaps</div>
                  <ul class="gap-list">${uj.match_gaps.map((g) => html`<li>${icon("alert", { size: 14 })}<span>${g}</span></li>`)}</ul>
                </div>` : ""}
              </div>`,
            })}

            ${panel({
              code: "ACTIONS",
              title: "Application tools",
              body: html`<div class="stack-sm">
                <button type="button" class="btn btn-primary btn-block" data-action="prepareApp">${icon("queue", { size: 15 })} ${uj.application_id ? "Open prepared application" : "Prepare application"}</button>
                <button type="button" class="btn btn-secondary btn-block" data-action="tailor">${icon("file", { size: 15 })} Tailor resume to job</button>
                <button type="button" class="btn btn-secondary btn-block" data-action="coverLetter">${icon("mail", { size: 15 })} Generate cover letter</button>
                <button type="button" class="btn btn-ghost btn-sm btn-block" data-action="setStatus" data-status="shortlisted">${icon("star", { size: 14 })} Shortlist role</button>
              </div>`,
            })}

            ${panel({
              code: "TRIAGE",
              title: "Status, labels & notes",
              body: html`<form data-submit="saveMeta" class="stack">
                <div class="form-grid">
                  ${select({ label: "Status", name: "status", value: uj.status, options: ["new", "viewed", "saved", "shortlisted", "queued", "applied", "dismissed", "archived"] })}
                  ${select({ label: "Priority", name: "priority", value: uj.priority || "normal", options: ["low", "normal", "high", "urgent"] })}
                </div>
                <label class="field">
                  <span class="field-label">Category</span>
                  <input name="category" value="${uj.category || ""}" placeholder="e.g. Target A, Stretch" />
                </label>
                <label class="field">
                  <span class="field-label">Labels (comma-separated)</span>
                  <input name="labels" data-type="list" value="${listText(uj.labels)}" placeholder="backend, remote-eu, referral" />
                </label>
                ${textarea({ label: "Private notes", name: "notes", rows: 4, value: uj.notes || "", placeholder: "Recruiter name, compensation notes, thoughts…" })}
                <button type="submit" class="btn btn-primary btn-sm">Save triage details</button>
              </form>`,
            })}
          </div>
        </div>
      `;
    },
    actions: {
      async load(view) {
        view.set({ loading: !view.state.item, error: null });
        try {
          const item = await api.get(`/jobs/${id}`);
          view.set({ item, loading: false, error: null });
        } catch (err) {
          view.set({ loading: false, error: err });
        }
      },
      reload(e, el, view) { view.actions.load(view); },
      async setStatus(e, el, view) {
        await withBusy(el, async () => {
          try {
            const updated = await api.patch(`/jobs/${id}`, { status: el.dataset.status });
            view.set({ item: updated });
            toast(`Status set to ${titleCase(updated.status)}.`, "success");
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async saveMeta(e, form, data, view) {
        const btn = form.querySelector("button[type=submit]");
        await withBusy(btn, async () => {
          try {
            const updated = await api.patch(`/jobs/${id}`, {
              status: data.status,
              priority: data.priority,
              category: data.category || null,
              labels: data.labels || [],
              notes: data.notes || null,
            });
            view.set({ item: updated });
            toast("Job details saved.", "success");
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async rematch(e, el, view) {
        await withBusy(el, async () => {
          try {
            const updated = await api.post(`/jobs/${id}/rematch`);
            view.set({ item: updated });
            toast(`Re-scored: ${updated.match_score}/100.`, "success");
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async prepareApp(e, el, view) {
        const uj = view.state.item;
        if (uj?.application_id) return navigate(`/app/applications/${uj.application_id}`);
        await withBusy(el, async () => {
          try {
            const app = await api.post("/applications", { user_job_id: uj.id });
            toast("Application prepared.", "success");
            refreshCounts();
            navigate(`/app/applications/${app.id}`);
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async tailor(e, el, view) {
        await withBusy(el, async () => {
          try {
            const res = await api.get("/resumes");
            openTailorModal(view.state.item, res.items || [], navigate);
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async coverLetter(e, el, view) {
        await withBusy(el, async () => {
          try {
            const res = await api.get("/resumes");
            openCoverLetterModal(view.state.item, res.items || [], navigate);
          } catch (err) {
            notifyError(err);
          }
        });
      },
    },
  };
}
