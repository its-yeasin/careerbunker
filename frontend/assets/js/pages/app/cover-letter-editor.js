// Cover Letter Editor (/app/cover-letters/:id).
import { api } from "../../lib/api.js";
import { attr, cx, html } from "../../lib/dom.js";
import { confirmDialog, copyText, notifyError, openModal, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import {
  badge, errorState, loading, panel, select, statusBadge, textarea, toggle,
} from "../../components/widgets.js";
import { closeDropdowns, debounce, dropdown, errorCallout, withBusy } from "../_kit.js";

const PLACEHOLDERS = ["{{company}}", "{{role}}", "{{name}}", "{{top_skills}}", "{{hiring_manager}}"];
const CL_EXPORT_FORMATS = [
  { value: "pdf", label: "PDF", icon: "file" },
  { value: "docx", label: "Word (.docx)", icon: "file" },
  { value: "txt", label: "Plain text (.txt)", icon: "file" },
];

export default function coverLetterEditor({ params, navigate }) {
  const id = params.id;
  let autosave = null;

  const persist = async (view) => {
    const item = view.state.item;
    if (!item) return;
    view.set({ saveState: "saving" });
    try {
      const updated = await api.put(`/cover-letters/${id}`, {
        title: item.title,
        body: item.body,
        tone: item.tone,
        is_template: !!item.is_template,
      });
      view.state.item = { ...view.state.item, ...updated };
      view.set({ saveState: "saved" });
    } catch (err) {
      view.set({ saveState: "error" });
      notifyError(err, "Failed to save cover letter");
    }
  };

  return {
    state: { item: null, saveState: "saved", loading: true, error: null },
    async init(view) {
      autosave = debounce(() => persist(view), 900);
      await view.actions.load(view);
    },
    onDestroy() {
      autosave?.cancel?.();
    },
    render(s) {
      if (s.loading) return loading("Opening cover letter");
      if (s.error) return errorState(s.error, "reload");
      const cl = s.item;
      const saveLabel = { saved: "Saved", saving: "Saving…", dirty: "Unsaved changes", error: "Save failed" }[s.saveState] || "";
      return html`
        <div class="mb-2">
          <a class="btn btn-ghost btn-xs" href="/app/cover-letters">${icon("chevronLeft", { size: 14 })} All cover letters</a>
        </div>

        <div class="editor-topbar">
          <div class="editor-topbar-left">
            <input type="text" value="${cl.title || ""}" aria-label="Cover letter title" data-input="editField" data-key="title" data-debounce="200" />
            <select aria-label="Tone" style="width:auto" data-change="editField" data-key="tone">
              ${["professional", "warm", "confident", "concise"].map((t) => html`<option value="${t}" ${attr("selected", cl.tone === t)}>${t.charAt(0).toUpperCase() + t.slice(1)}</option>`)}
            </select>
            ${statusBadge(cl.status || "draft")}
            ${cl.is_template ? badge("Template", "info") : ""}
            <span class="${cx("save-state", s.saveState)}">${saveLabel}</span>
          </div>
          <div class="row row-wrap" style="gap:6px">
            ${cl.job_id ? html`<button type="button" class="btn btn-secondary btn-sm" data-action="regenerate">${icon("wand", { size: 14 })} Regenerate</button>` : ""}
            <button type="button" class="btn btn-secondary btn-sm" data-action="saveNow">${icon("check", { size: 14 })} Save</button>
            ${cl.status !== "approved" ? html`<button type="button" class="btn btn-success btn-sm" data-action="approve">${icon("checkCircle", { size: 14 })} Approve</button>` : ""}
            ${dropdown({
              label: "Export",
              iconName: "download",
              btnCls: "btn btn-primary btn-sm",
              items: CL_EXPORT_FORMATS.map((f) => ({ ...f, action: "exportFmt" })),
            })}
            <button type="button" class="icon-btn sm" data-action="del" title="Delete" aria-label="Delete cover letter">${icon("trash", { size: 15 })}</button>
          </div>
        </div>

        <div class="cl-editor-layout">
          ${panel({
            code: "EDITOR",
            title: "Draft content",
            actions: html`<button type="button" class="btn btn-ghost btn-xs" data-action="copyBody">${icon("copy", { size: 13 })} Copy</button>`,
            body: html`<div class="stack">
              <div class="placeholder-bar">
                <span class="tiny mono muted">Insert placeholder:</span>
                ${PLACEHOLDERS.map((ph) => html`<button type="button" class="placeholder-btn" data-action="insertPlaceholder" data-value="${ph}">${ph}</button>`)}
              </div>
              <label class="field">
                <span class="sr-only">Cover letter body</span>
                <textarea id="cl-body-input" rows="22" data-input="editField" data-key="body" data-debounce="150" placeholder="Write your cover letter…">${cl.body || ""}</textarea>
              </label>
              ${toggle({ label: "Mark as reusable template", name: "is_template", checked: !!cl.is_template, change: "toggleTemplate", help: "Templates appear as optional starters when generating new job-specific letters." })}
            </div>`,
          })}

          <div>
            <div class="doc-preview-wrap" aria-label="Cover letter preview">
              <article class="doc-preview tpl-classic cl-preview">
                <header style="text-align:left;border-bottom:1px solid #ddd;padding-bottom:10px;margin-bottom:18px">
                  <h1 style="font-size:18px">${cl.title || "Cover Letter"}</h1>
                  ${(cl.company || cl.role_title) ? html`<div class="doc-sub">${[cl.role_title, cl.company].filter(Boolean).join(" — ")}</div>` : ""}
                </header>
                <div>${cl.body || "Start typing to preview your letter."}</div>
              </article>
            </div>
          </div>
        </div>
      `;
    },
    actions: {
      async load(view) {
        view.set({ loading: true, error: null });
        try {
          const item = await api.get(`/cover-letters/${id}`);
          view.set({ item, saveState: "saved", loading: false, error: null });
        } catch (err) {
          view.set({ loading: false, error: err });
        }
      },
      reload(e, el, view) { view.actions.load(view); },
      editField(e, el, view) {
        view.state.item[el.dataset.key] = el.value;
        view.set({ saveState: "dirty" });
        autosave?.();
      },
      toggleTemplate(e, el, view) {
        view.state.item.is_template = !!el.checked;
        view.set({ saveState: "dirty" });
        autosave?.();
      },
      insertPlaceholder(e, el, view) {
        const ph = el.dataset.value;
        const ta = view.el.querySelector("#cl-body-input");
        if (!ta) return;
        const start = ta.selectionStart ?? ta.value.length;
        const end = ta.selectionEnd ?? ta.value.length;
        const next = ta.value.slice(0, start) + ph + ta.value.slice(end);
        ta.value = next;
        ta.focus();
        ta.selectionStart = ta.selectionEnd = start + ph.length;
        view.state.item.body = next;
        view.set({ saveState: "dirty" });
        autosave?.();
      },
      copyBody(e, el, view) {
        if (view.state.item?.body) copyText(view.state.item.body, "Cover letter copied.");
      },
      async saveNow(e, el, view) {
        autosave?.cancel?.();
        await withBusy(el, () => persist(view));
        if (view.state.saveState === "saved") toast("Cover letter saved.", "success");
      },
      async approve(e, el, view) {
        await withBusy(el, async () => {
          try {
            await persist(view);
            const updated = await api.post(`/cover-letters/${id}/approve`);
            view.set({ item: { ...view.state.item, ...updated, status: "approved" } });
            toast("Cover letter approved.", "success");
          } catch (err) {
            notifyError(err);
          }
        });
      },
      regenerate(e, el, view) {
        const cl = view.state.item;
        const modalView = {
          state: { error: null },
          render: (ms) => html`<form data-submit="submit" class="stack">
            <p class="small muted" style="margin:0">Generates a fresh draft for the linked job and replaces the current draft text.</p>
            <div class="form-grid">
              ${select({ label: "Tone", name: "tone", value: cl.tone || "professional", options: ["professional", "warm", "confident", "concise"] })}
              ${select({ label: "Length", name: "length", value: "medium", options: ["short", "medium", "long"] })}
            </div>
            ${textarea({ label: "Extra context (optional)", name: "extra_context", rows: 3, placeholder: "Focus on distributed systems, leadership, or a recent project…" })}
            ${errorCallout(ms.error)}
            <footer class="modal-foot">
              <button type="button" class="btn btn-ghost" data-action="cancel">Cancel</button>
              <button type="submit" class="btn btn-primary">${icon("wand", { size: 15 })} Regenerate</button>
            </footer>
          </form>`,
          actions: {
            cancel(ev, b, v) { v.close(undefined); },
            async submit(ev, form, data, v) {
              const btn = form.querySelector("button[type=submit]");
              await withBusy(btn, async () => {
                try {
                  const gen = await api.post("/cover-letters/generate", {
                    job_id: cl.job_id,
                    resume_id: cl.resume_id || undefined,
                    tone: data.tone,
                    length: data.length,
                    extra_context: data.extra_context || undefined,
                  });
                  const updated = await api.put(`/cover-letters/${id}`, {
                    body: gen.body,
                    tone: data.tone,
                  });
                  if (gen.id && gen.id !== id) {
                    try { await api.del(`/cover-letters/${gen.id}`); } catch { /* ignore cleanup */ }
                  }
                  const ta = view.el.querySelector("#cl-body-input");
                  if (ta) ta.value = updated.body || gen.body || "";
                  view.set({ item: { ...view.state.item, ...updated, body: updated.body || gen.body }, saveState: "saved" });
                  toast("Draft regenerated.", "success");
                  v.close(true);
                } catch (err) {
                  v.set({ error: err });
                }
              });
            },
          },
        };
        openModal({ title: "Regenerate Cover Letter", size: "sm", view: modalView });
      },
      async exportFmt(e, el, view) {
        closeDropdowns(view.el);
        const fmt = el.dataset.value;
        const slug = String(view.state.item?.title || "cover-letter").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "cover-letter";
        try {
          await persist(view);
          await api.download(`/cover-letters/${id}/export`, { format: fmt }, `${slug}.${fmt}`);
          toast(`Exported ${fmt.toUpperCase()}.`, "success");
        } catch (err) {
          notifyError(err);
        }
      },
      async del() {
        const ok = await confirmDialog({ title: "Delete cover letter?", message: "This permanently deletes this cover letter.", confirmLabel: "Delete", danger: true });
        if (!ok) return;
        try {
          await api.del(`/cover-letters/${id}`);
          toast("Cover letter deleted.", "success");
          navigate("/app/cover-letters", { replace: true });
        } catch (err) {
          notifyError(err);
        }
      },
    },
  };
}
