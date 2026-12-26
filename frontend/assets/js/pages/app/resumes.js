// Resume Builder list page (/app/resumes).
import { api } from "../../lib/api.js";
import { cx, html } from "../../lib/dom.js";
import { timeAgo, titleCase } from "../../lib/format.js";
import { confirmDialog, notifyError, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import {
  badge, emptyState, errorState, field, loading, pageHeader, scoreGauge, select, toggle,
} from "../../components/widgets.js";
import { EXPORT_FORMATS, closeDropdowns, dropdown, formModal, withBusy } from "../_kit.js";

const TEMPLATES = [
  { value: "bunker", label: "Bunker — Modern bold with signal accent" },
  { value: "classic", label: "Classic — Serif academic / executive" },
  { value: "compact", label: "Compact — Dense single-page layout" },
];

export default function resumes({ navigate }) {
  return {
    state: { items: [], loading: true, error: null },
    async init(view) {
      await view.actions.load(view);
    },
    render(s) {
      return html`
        ${pageHeader({
          code: "DOSSIER-04 · RESUMES",
          title: "Resume Builder",
          description: "ATS-safe, structured resumes linked to your dossier. Export to selectable PDF, DOCX, TXT, Markdown, or JSON.",
          actions: html`
            <button type="button" class="btn btn-secondary btn-sm" data-action="reload">${icon("refresh", { size: 14 })} Refresh</button>
            <button type="button" class="btn btn-primary btn-sm" data-action="create">${icon("plus", { size: 14 })} New resume</button>
          `,
        })}

        ${s.loading
          ? loading("Loading resumes")
          : s.error
            ? errorState(s.error, "reload")
            : s.items.length
              ? html`<div class="resume-grid">
                ${s.items.map((r) => html`<article class="${cx("resume-card", r.is_default && "is-default")}" data-key="${r.id}">
                  <div class="resume-card-top">
                    <div style="min-width:0">
                      <a href="/app/resumes/${r.id}" class="resume-card-title truncate" style="display:block">${r.title}</a>
                      <div class="small muted truncate mt-0">${r.target_role || "General role"}</div>
                    </div>
                    <button type="button" class="${cx("icon-btn sm", r.is_default && "accent")}" data-action="setDefault" data-id="${r.id}" title="${r.is_default ? "Default resume" : "Set as default"}" aria-label="${r.is_default ? "Default resume" : "Set as default"}">${icon("star", { size: 16 })}</button>
                  </div>

                  <div class="resume-card-meta">
                    ${badge(titleCase(r.template || "bunker"), "outline")}
                    ${r.is_default ? badge("Default", "accent") : ""}
                    ${r.job_id ? badge("Tailored", "info") : ""}
                    ${r.ats_score != null ? scoreGauge(r.ats_score, { size: "sm" }) : html`<span class="tiny mono muted">ATS unchecked</span>`}
                  </div>

                  <div class="tiny mono muted">Updated ${timeAgo(r.updated_at || r.created_at)}</div>

                  <div class="resume-card-foot">
                    <div class="row" style="gap:6px">
                      <a href="/app/resumes/${r.id}" class="btn btn-primary btn-xs">${icon("edit", { size: 13 })} Edit</a>
                      ${dropdown({
                        label: "Export",
                        iconName: "download",
                        btnCls: "btn btn-secondary btn-xs",
                        items: EXPORT_FORMATS.map((f) => ({ ...f, action: "exportFmt", id: r.id })),
                      })}
                    </div>
                    <div class="row" style="gap:2px">
                      <button type="button" class="icon-btn sm" data-action="duplicate" data-id="${r.id}" title="Duplicate" aria-label="Duplicate resume">${icon("copy", { size: 15 })}</button>
                      <button type="button" class="icon-btn sm" data-action="del" data-id="${r.id}" title="Delete" aria-label="Delete resume">${icon("trash", { size: 15 })}</button>
                    </div>
                  </div>
                </article>`)}
              </div>`
              : emptyState({
                iconName: "file",
                title: "No resumes created yet",
                message: "Generate your first ATS-safe resume directly from your Candidate Profile or start from scratch.",
                action: html`<button type="button" class="btn btn-primary btn-sm" data-action="create">${icon("plus", { size: 14 })} Create from profile</button>`,
              })}
      `;
    },
    actions: {
      async load(view) {
        view.set({ loading: !view.state.items.length && view.state.loading, error: null });
        try {
          const res = await api.get("/resumes");
          view.set({ items: res.items || [], loading: false, error: null });
        } catch (err) {
          view.set({ loading: false, error: err });
        }
      },
      reload(e, el, view) { view.actions.load(view); },
      create() {
        formModal({
          title: "Create Resume",
          subtitle: "Pre-populate from your Candidate Profile or start with an empty structure.",
          size: "sm",
          submitLabel: "Create & open editor",
          initial: { template: "bunker", from_profile: true },
          fields: (d) => html`<div class="stack">
            ${field({ label: "Resume title", name: "title", required: true, value: d.title || "", placeholder: "e.g. Senior Backend Engineer 2026" })}
            ${field({ label: "Target role", name: "target_role", value: d.target_role || "", placeholder: "Optional role label" })}
            ${select({ label: "Template", name: "template", value: d.template || "bunker", options: TEMPLATES })}
            ${toggle({ label: "Seed from candidate profile", name: "from_profile", checked: d.from_profile !== false, help: "Copies basics, summary, skills, experience, education, projects, and certs." })}
          </div>`,
          onSubmit: async (data) => {
            const created = await api.post("/resumes", {
              title: data.title,
              target_role: data.target_role || undefined,
              template: data.template || "bunker",
              from_profile: !!data.from_profile,
            });
            toast("Resume created.", "success");
            navigate(`/app/resumes/${created.id}`);
          },
        });
      },
      async setDefault(e, el, view) {
        const id = el.dataset.id;
        await withBusy(el, async () => {
          try {
            await api.post(`/resumes/${id}/default`);
            toast("Default resume updated.", "success");
            await view.actions.load(view);
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async duplicate(e, el, view) {
        await withBusy(el, async () => {
          try {
            const copy = await api.post(`/resumes/${el.dataset.id}/duplicate`);
            toast(`Duplicated as "${copy.title}".`, "success");
            await view.actions.load(view);
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async del(e, el, view) {
        const ok = await confirmDialog({ title: "Delete resume?", message: "This permanently deletes this resume version.", confirmLabel: "Delete", danger: true });
        if (!ok) return;
        try {
          await api.del(`/resumes/${el.dataset.id}`);
          toast("Resume deleted.", "success");
          await view.actions.load(view);
        } catch (err) {
          notifyError(err);
        }
      },
      async exportFmt(e, el, view) {
        closeDropdowns(view.el);
        const id = el.dataset.id;
        const fmt = el.dataset.value;
        const row = view.state.items.find((r) => r.id === id);
        const slug = String(row?.title || "resume").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "resume";
        try {
          await api.download(`/resumes/${id}/export`, { format: fmt }, `${slug}.${fmt}`);
          toast(`Exported ${fmt.toUpperCase()}.`, "success");
        } catch (err) {
          notifyError(err);
        }
      },
    },
  };
}
