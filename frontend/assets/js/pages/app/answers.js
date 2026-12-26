// Answer Library page (/app/answers).
import { api } from "../../lib/api.js";
import { attr, cx, html } from "../../lib/dom.js";
import { timeAgo, titleCase } from "../../lib/format.js";
import { confirmDialog, copyText, notifyError, openModal, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import {
  emptyState, errorState, field, loading, pageHeader, select, textarea,
} from "../../components/widgets.js";
import { errorCallout, listText, verifyFlag, withBusy } from "../_kit.js";

const ANSWER_TYPES = ["text", "yes_no", "number", "choice", "url", "date"];
const DEFAULT_CATEGORIES = ["general", "eligibility", "compensation", "experience", "motivation", "logistics", "diversity", "legal"];

function openAnswerModal(existing, categories, onDone) {
  const isEdit = !!existing;
  const catOptions = Array.from(new Set([...DEFAULT_CATEGORIES, ...(categories || [])]));
  const modalView = {
    state: {
      question: existing?.question || "",
      answer: existing?.answer || "",
      answer_type: existing?.answer_type || "text",
      category: existing?.category || "general",
      platform: existing?.platform || "",
      tags: listText(existing?.tags),
      verified: existing ? !!existing.verified : true,
      draftInfo: null,
      error: null,
    },
    render: (s) => html`<form data-submit="submit" class="stack" novalidate>
      <label class="field">
        <span class="field-label">Question<i class="req">*</i></span>
        <input name="question" required value="${s.question}" data-input="sync" data-key="question" data-debounce="0" placeholder="e.g. Are you legally authorized to work in the United States?" />
      </label>
      <div class="form-grid-3">
        ${select({ label: "Category", name: "category", value: s.category, options: catOptions })}
        ${select({ label: "Answer type", name: "answer_type", value: s.answer_type, options: ANSWER_TYPES })}
        ${field({ label: "Platform (blank = all)", name: "platform", value: s.platform, placeholder: "greenhouse, lever…" })}
      </div>
      <div class="stack-sm">
        <div class="row-between">
          <span class="field-label">Answer</span>
          <button type="button" class="btn btn-secondary btn-xs" data-action="draft">${icon("wand", { size: 13 })} Draft with AI</button>
        </div>
        <textarea name="answer" rows="5" placeholder="Your reusable, accurate response…" data-input="sync" data-key="answer" data-debounce="0">${s.answer}</textarea>
      </div>
      ${s.draftInfo ? html`<div class="answer-draft-box">
        <div class="row-between">
          <span class="tiny mono">DRAFT ENGINE: ${(s.draftInfo.engine || "local").toUpperCase()} · GROUNDED ON: ${(s.draftInfo.grounded_on || []).join(", ") || "verified profile"}</span>
          ${verifyFlag(false)}
        </div>
        <span class="tiny muted">AI/local drafts are never auto-marked verified. Review the text carefully before saving or verifying.</span>
      </div>` : ""}
      ${field({ label: "Tags (comma-separated)", name: "tags", dataType: "list", value: s.tags, placeholder: "visa, work-auth" })}
      <label class="check-row">
        <input type="checkbox" name="verified" ${attr("checked", s.verified)} data-change="toggleVer" />
        <span>I confirm this answer is accurate and verified for applications</span>
      </label>
      ${errorCallout(s.error)}
      <footer class="modal-foot">
        <button type="button" class="btn btn-ghost" data-action="cancel">Cancel</button>
        <button type="submit" class="btn btn-primary">${isEdit ? "Save changes" : "Add to library"}</button>
      </footer>
    </form>`,
    actions: {
      cancel(e, el, v) { v.close(undefined); },
      sync(e, el, v) { v.state[el.dataset.key] = el.value; },
      toggleVer(e, el, v) { v.set({ verified: !!el.checked }); },
      async draft(e, el, v) {
        const form = el.closest("form");
        const q = String(form?.querySelector("[name=question]")?.value || v.state.question || "").trim();
        const at = form?.querySelector("[name=answer_type]")?.value || "text";
        if (!q) {
          v.set({ error: { message: "Enter a question first so the drafter knows what to answer." } });
          return;
        }
        v.set({ error: null });
        await withBusy(el, async () => {
          try {
            const res = await api.post("/answers/draft", { question: q, answer_type: at });
            v.set({
              question: q,
              answer: res.answer || "",
              draftInfo: res,
              verified: false, // Drafts ALWAYS start unverified.
            });
            const ta = form?.querySelector("[name=answer]");
            if (ta) ta.value = res.answer || "";
            toast("Draft generated (flagged unverified).", "info");
          } catch (err) {
            v.set({ error: err });
          }
        });
      },
      async submit(e, form, data, v) {
        const q = String(data.question || "").trim();
        if (!q) {
          v.set({ error: { message: "Question is required." } });
          return;
        }
        const payload = {
          question: q,
          answer: String(data.answer || ""),
          answer_type: data.answer_type || "text",
          category: data.category || "general",
          platform: String(data.platform || "").trim(),
          tags: data.tags || [],
          verified: v.state.draftInfo && !data.verified ? false : !!data.verified,
        };
        const btn = form.querySelector("button[type=submit]");
        await withBusy(btn, async () => {
          try {
            if (isEdit) await api.put(`/answers/${existing.id}`, payload);
            else await api.post("/answers", payload);
            toast(isEdit ? "Answer updated." : "Answer saved to library.", "success");
            v.close(true);
            await onDone();
          } catch (err) {
            v.set({ error: err });
          }
        });
      },
    },
  };
  return openModal({ title: isEdit ? "Edit Answer" : "New Answer Entry", subtitle: "Used to populate recurring application screening questions.", size: "md", view: modalView });
}

export default function answers() {
  return {
    state: {
      items: [],
      categories: DEFAULT_CATEGORIES,
      filters: { q: "", category: "", platform: "", verified: "" },
      loading: true,
      error: null,
    },
    async init(view) {
      await view.actions.load(view);
    },
    render(s) {
      const f = s.filters;
      const catOptions = Array.from(new Set([...DEFAULT_CATEGORIES, ...(s.categories || [])]));
      return html`
        ${pageHeader({
          code: "DOSSIER-03 · ANSWERS",
          title: "Answer Library",
          description: "Verified responses for recurring screening questions. AI drafts are always grounded on verified profile facts and start unverified.",
          actions: html`
            <button type="button" class="btn btn-secondary btn-sm" data-action="quickDraft">${icon("wand", { size: 14 })} Draft with AI</button>
            <button type="button" class="btn btn-primary btn-sm" data-action="add">${icon("plus", { size: 14 })} Add answer</button>
          `,
        })}

        <div class="filters">
          <label class="search-input">
            ${icon("search", { size: 15 })}
            <input type="search" placeholder="Search questions or answers…" value="${f.q}" data-input="search" aria-label="Search answers" />
          </label>
          <select aria-label="Category" data-change="filter" data-key="category">
            <option value="" ${attr("selected", !f.category)}>All categories</option>
            ${catOptions.map((c) => html`<option value="${c}" ${attr("selected", f.category === c)}>${titleCase(c)}</option>`)}
          </select>
          <input style="width:160px" placeholder="Platform filter…" value="${f.platform}" data-input="platformFilter" aria-label="Filter by platform" />
          <select aria-label="Verification status" data-change="filter" data-key="verified">
            <option value="" ${attr("selected", !f.verified)}>All status</option>
            <option value="true" ${attr("selected", f.verified === "true")}>Verified only</option>
            <option value="false" ${attr("selected", f.verified === "false")}>Unverified only</option>
          </select>
        </div>

        ${s.loading
          ? loading("Loading answer library")
          : s.error
            ? errorState(s.error, "reload")
            : s.items.length
              ? html`<div class="stack-sm">
                ${s.items.map((row) => html`<article class="${cx("answer-card", !row.verified && "unverified")}" data-key="${row.id}">
                  <div class="row-between row-wrap">
                    <div class="answer-q grow">${row.question}</div>
                    <div class="row" style="gap:6px">
                      ${verifyFlag(!!row.verified)}
                      <span class="badge badge-neutral">${titleCase(row.category || "general")}</span>
                      ${row.platform ? html`<span class="badge badge-outline">${row.platform}</span>` : ""}
                    </div>
                  </div>
                  ${row.answer ? html`<div class="answer-body">${row.answer}</div>` : html`<p class="small muted" style="margin:0">No answer text yet.</p>`}
                  <div class="answer-foot">
                    <div class="row row-wrap" style="gap:8px">
                      <span class="tiny mono muted">${titleCase(row.answer_type || "text")} · Used ${row.usage_count ?? 0}x${row.last_used_at ? ` · ${timeAgo(row.last_used_at)}` : ""}</span>
                      ${(row.tags || []).map((t) => html`<span class="chip">${t}</span>`)}
                    </div>
                    <div class="row" style="gap:4px">
                      <button type="button" class="${cx("btn btn-xs", row.verified ? "btn-ghost" : "btn-success")}" data-action="toggleVerify" data-id="${row.id}" data-verified="${row.verified ? "false" : "true"}">${icon(row.verified ? "x" : "check", { size: 12 })} ${row.verified ? "Mark unverified" : "Verify"}</button>
                      <button type="button" class="icon-btn sm" data-action="copy" data-id="${row.id}" title="Copy answer" aria-label="Copy answer">${icon("copy", { size: 15 })}</button>
                      <button type="button" class="icon-btn sm" data-action="edit" data-id="${row.id}" title="Edit" aria-label="Edit answer">${icon("edit", { size: 15 })}</button>
                      <button type="button" class="icon-btn sm" data-action="del" data-id="${row.id}" title="Delete" aria-label="Delete answer">${icon("trash", { size: 15 })}</button>
                    </div>
                  </div>
                </article>`)}
              </div>`
              : emptyState({
                iconName: "library",
                title: "No answers yet",
                message: "Add your recurring screening question answers or generate a grounded draft from your verified profile.",
                action: html`<button type="button" class="btn btn-primary btn-sm" data-action="add">${icon("plus", { size: 14 })} Add answer</button>`,
              })}
      `;
    },
    actions: {
      async load(view) {
        view.set({ loading: !view.state.items.length && view.state.loading, error: null });
        const f = view.state.filters;
        try {
          const res = await api.get("/answers", {
            q: f.q || undefined,
            category: f.category || undefined,
            platform: f.platform || undefined,
            verified: f.verified || undefined,
          });
          view.set({ items: res.items || [], categories: res.categories || DEFAULT_CATEGORIES, loading: false, error: null });
        } catch (err) {
          view.set({ loading: false, error: err });
        }
      },
      reload(e, el, view) { view.actions.load(view); },
      search(e, el, view) { view.state.filters.q = el.value.trim(); view.actions.load(view); },
      platformFilter(e, el, view) { view.state.filters.platform = el.value.trim(); view.actions.load(view); },
      filter(e, el, view) { view.state.filters[el.dataset.key] = el.value; view.actions.load(view); },
      add(e, el, view) { openAnswerModal(null, view.state.categories, () => view.actions.load(view)); },
      quickDraft(e, el, view) { openAnswerModal({ verified: false }, view.state.categories, () => view.actions.load(view)); },
      edit(e, el, view) {
        const row = view.state.items.find((r) => r.id === el.dataset.id);
        if (row) openAnswerModal(row, view.state.categories, () => view.actions.load(view));
      },
      copy(e, el, view) {
        const row = view.state.items.find((r) => r.id === el.dataset.id);
        if (row?.answer) copyText(row.answer, "Answer copied.");
      },
      async toggleVerify(e, el, view) {
        const id = el.dataset.id;
        const verified = el.dataset.verified === "true";
        await withBusy(el, async () => {
          try {
            const updated = await api.post(`/answers/${id}/verify`, { verified });
            view.set({ items: view.state.items.map((r) => (r.id === id ? updated : r)) });
            toast(verified ? "Answer verified." : "Marked unverified.", "success");
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async del(e, el, view) {
        const ok = await confirmDialog({ title: "Delete answer?", message: "Remove this question and answer from your library?", confirmLabel: "Delete", danger: true });
        if (!ok) return;
        try {
          await api.del(`/answers/${el.dataset.id}`);
          toast("Answer deleted.", "success");
          await view.actions.load(view);
        } catch (err) {
          notifyError(err);
        }
      },
    },
  };
}
