// Cover Letters list & generator page (/app/cover-letters).
import { api } from "../../lib/api.js";
import { attr, html } from "../../lib/dom.js";
import { timeAgo, titleCase } from "../../lib/format.js";
import { confirmDialog, notifyError, openModal, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import {
  badge, emptyState, errorState, field, loading, pageHeader,
  select, statusBadge, textarea, toggle,
} from "../../components/widgets.js";
import { closeDropdowns, dropdown, errorCallout, formModal, withBusy } from "../_kit.js";

const CL_EXPORT_FORMATS = [
  { value: "pdf", label: "PDF", icon: "file" },
  { value: "docx", label: "Word (.docx)", icon: "file" },
  { value: "txt", label: "Plain text (.txt)", icon: "file" },
];

function openGenerateModal(jobs, resumes, templates, navigate) {
  const modalView = {
    state: { error: null },
    render: (s) => html`<form data-submit="submit" class="stack" novalidate>
      ${jobs.length
        ? select({
          label: "Target job",
          name: "job_id",
          value: jobs[0]?.job_id || jobs[0]?.job?.id || jobs[0]?.id,
          options: jobs.map((uj) => ({ value: uj.job_id || uj.job?.id || uj.id, label: `${uj.job?.title || "Job"} — ${uj.job?.company || ""}` })),
        })
        : html`<div class="callout callout-warning">${icon("alert", { size: 15 })}<div>No jobs found yet. Discover or import a job before generating a targeted letter.</div></div>`}
      <div class="form-grid">
        ${select({ label: "Tone", name: "tone", value: "professional", options: ["professional", "warm", "confident", "concise"] })}
        ${select({ label: "Length", name: "length", value: "medium", options: ["short", "medium", "long"] })}
      </div>
      ${resumes.length ? select({
        label: "Resume context (optional)",
        name: "resume_id",
        value: (resumes.find((r) => r.is_default) || resumes[0])?.id || "",
        placeholder: "Profile only",
        options: resumes.map((r) => ({ value: r.id, label: r.title })),
      }) : ""}
      ${templates.length ? select({
        label: "Base template (optional)",
        name: "template_id",
        value: "",
        placeholder: "No template",
        options: templates.map((t) => ({ value: t.id, label: t.title })),
      }) : ""}
      ${textarea({ label: "Extra context (optional)", name: "extra_context", rows: 3, placeholder: "Mention a specific product, team goal, or project…" })}
      ${errorCallout(s.error)}
      <footer class="modal-foot">
        <button type="button" class="btn btn-ghost" data-action="cancel">Cancel</button>
        <button type="submit" class="btn btn-primary" ${jobs.length ? "" : "disabled"}>${icon("wand", { size: 15 })} Generate letter</button>
      </footer>
    </form>`,
    actions: {
      cancel(e, el, v) { v.close(undefined); },
      async submit(e, form, data, v) {
        if (!data.job_id) return;
        const btn = form.querySelector("button[type=submit]");
        await withBusy(btn, async () => {
          try {
            const cl = await api.post("/cover-letters/generate", {
              job_id: data.job_id,
              resume_id: data.resume_id || undefined,
              template_id: data.template_id || undefined,
              tone: data.tone,
              length: data.length,
              extra_context: data.extra_context || undefined,
            });
            toast("Cover letter generated as draft.", "success");
            v.close(cl);
            navigate(`/app/cover-letters/${cl.id}`);
          } catch (err) {
            v.set({ error: err });
          }
        });
      },
    },
  };
  return openModal({ title: "Generate Cover Letter", subtitle: "Creates a draft grounded in your profile and selected job.", size: "md", view: modalView });
}

export default function coverLetters({ navigate }) {
  return {
    state: { items: [], statusFilter: "", loading: true, error: null },
    async init(view) {
      await view.actions.load(view);
    },
    render(s) {
      return html`
        ${pageHeader({
          code: "DOSSIER-05 · LETTERS",
          title: "Cover Letters",
          description: "Manage reusable templates and job-specific drafts. Approve letters before attaching them to applications.",
          actions: html`
            <button type="button" class="btn btn-secondary btn-sm" data-action="createManual">${icon("plus", { size: 14 })} Blank / template</button>
            <button type="button" class="btn btn-primary btn-sm" data-action="openGenerate">${icon("wand", { size: 14 })} Generate letter</button>
          `,
        })}

        <div class="filters">
          <select aria-label="Filter by status" data-change="filterStatus">
            <option value="" ${attr("selected", !s.statusFilter)}>All statuses</option>
            <option value="draft" ${attr("selected", s.statusFilter === "draft")}>Draft</option>
            <option value="approved" ${attr("selected", s.statusFilter === "approved")}>Approved</option>
          </select>
          <button type="button" class="btn btn-ghost btn-sm" data-action="reload">${icon("refresh", { size: 14 })} Refresh</button>
        </div>

        ${s.loading
          ? loading("Loading cover letters")
          : s.error
            ? errorState(s.error, "reload")
            : s.items.length
              ? html`<div class="cl-grid">
                ${s.items.map((cl) => html`<article class="cl-card" data-key="${cl.id}">
                  <div class="row-between" style="align-items:flex-start">
                    <div style="min-width:0">
                      <a href="/app/cover-letters/${cl.id}" class="resume-card-title truncate" style="display:block">${cl.title}</a>
                      <div class="small muted truncate">${[cl.company, cl.role_title].filter(Boolean).join(" · ") || (cl.is_template ? "Reusable template" : "General letter")}</div>
                    </div>
                    ${statusBadge(cl.status || "draft")}
                  </div>
                  <div class="row row-wrap" style="gap:6px">
                    ${badge(titleCase(cl.tone || "professional"), "outline")}
                    ${cl.is_template ? badge("Template", "info") : ""}
                    ${cl.generated_by && cl.generated_by !== "manual" ? badge(`By ${cl.generated_by}`, "neutral") : ""}
                  </div>
                  ${cl.excerpt ? html`<p class="cl-excerpt clamp-3">${cl.excerpt}</p>` : ""}
                  <div class="tiny mono muted">Updated ${timeAgo(cl.updated_at)}</div>
                  <div class="resume-card-foot">
                    <div class="row" style="gap:6px">
                      <a href="/app/cover-letters/${cl.id}" class="btn btn-primary btn-xs">${icon("edit", { size: 13 })} Edit</a>
                      ${dropdown({
                        label: "Export",
                        iconName: "download",
                        btnCls: "btn btn-secondary btn-xs",
                        items: CL_EXPORT_FORMATS.map((f) => ({ ...f, action: "exportFmt", id: cl.id })),
                      })}
                    </div>
                    <div class="row" style="gap:4px">
                      ${cl.status !== "approved" ? html`<button type="button" class="btn btn-success btn-xs" data-action="approve" data-id="${cl.id}">Approve</button>` : ""}
                      <button type="button" class="icon-btn sm" data-action="del" data-id="${cl.id}" aria-label="Delete">${icon("trash", { size: 15 })}</button>
                    </div>
                  </div>
                </article>`)}
              </div>`
              : emptyState({
                iconName: "mail",
                title: "No cover letters yet",
                message: "Generate a tailored draft for a discovered job or create a reusable template using placeholders like {{company}} and {{role}}.",
                action: html`<button type="button" class="btn btn-primary btn-sm" data-action="openGenerate">${icon("wand", { size: 14 })} Generate letter</button>`,
              })}
      `;
    },
    actions: {
      async load(view) {
        view.set({ loading: !view.state.items.length && view.state.loading, error: null });
        try {
          const res = await api.get("/cover-letters", view.state.statusFilter ? { status: view.state.statusFilter } : undefined);
          view.set({ items: res.items || [], loading: false, error: null });
        } catch (err) {
          view.set({ loading: false, error: err });
        }
      },
      reload(e, el, view) { view.actions.load(view); },
      filterStatus(e, el, view) {
        view.state.statusFilter = el.value;
        view.actions.load(view);
      },
      createManual() {
        formModal({
          title: "New Cover Letter or Template",
          subtitle: "Placeholders supported: {{company}} {{role}} {{name}} {{top_skills}} {{hiring_manager}}",
          size: "md",
          submitLabel: "Create & open editor",
          initial: { tone: "professional", is_template: false },
          fields: (d) => html`<div class="stack">
            ${field({ label: "Title", name: "title", required: true, value: d.title || "", placeholder: "e.g. Backend Template" })}
            ${select({ label: "Tone", name: "tone", value: d.tone || "professional", options: ["professional", "warm", "confident", "concise"] })}
            ${textarea({ label: "Body", name: "body", rows: 8, value: d.body || "", placeholder: "Dear {{hiring_manager}},\n\nI'm excited to apply for the {{role}} role at {{company}}…" })}
            ${toggle({ label: "Save as reusable template", name: "is_template", checked: !!d.is_template })}
          </div>`,
          onSubmit: async (data) => {
            const cl = await api.post("/cover-letters", {
              title: data.title,
              body: data.body || "",
              tone: data.tone || "professional",
              is_template: !!data.is_template,
            });
            toast("Cover letter created.", "success");
            navigate(`/app/cover-letters/${cl.id}`);
          },
        });
      },
      async openGenerate(e, el, view) {
        await withBusy(el, async () => {
          try {
            const [jobsRes, resRes] = await Promise.all([
              api.get("/jobs", { view: "all", page_size: 50, sort: "score" }).catch(() => ({ items: [] })),
              api.get("/resumes").catch(() => ({ items: [] })),
            ]);
            const templates = (view.state.items || []).filter((c) => c.is_template);
            openGenerateModal(jobsRes.items || [], resRes.items || [], templates, navigate);
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async approve(e, el, view) {
        await withBusy(el, async () => {
          try {
            await api.post(`/cover-letters/${el.dataset.id}/approve`);
            toast("Cover letter approved.", "success");
            await view.actions.load(view);
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async del(e, el, view) {
        const ok = await confirmDialog({ title: "Delete cover letter?", message: "This removes the letter permanently.", confirmLabel: "Delete", danger: true });
        if (!ok) return;
        try {
          await api.del(`/cover-letters/${el.dataset.id}`);
          toast("Cover letter deleted.", "success");
          await view.actions.load(view);
        } catch (err) {
          notifyError(err);
        }
      },
      async exportFmt(e, el, view) {
        closeDropdowns(view.el);
        const id = el.dataset.id;
        const fmt = el.dataset.value;
        const row = view.state.items.find((c) => c.id === id);
        const slug = String(row?.title || "cover-letter").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "cover-letter";
        try {
          await api.download(`/cover-letters/${id}/export`, { format: fmt }, `${slug}.${fmt}`);
          toast(`Exported ${fmt.toUpperCase()}.`, "success");
        } catch (err) {
          notifyError(err);
        }
      },
    },
  };
}
