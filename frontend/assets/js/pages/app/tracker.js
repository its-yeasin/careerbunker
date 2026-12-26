// Application Tracker — Kanban pipeline (drag-and-drop) & searchable table view.
import { api } from "../../lib/api.js";
import { cx, html } from "../../lib/dom.js";
import { fmtDate, fromLocalInput, statusLabel, timeAgo, titleCase } from "../../lib/format.js";
import { setQuery } from "../../lib/router.js";
import { confirmDialog, notifyError, openModal, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import { badge, companyLogo, emptyState, errorState, loading, pageHeader, pagination, priorityBadge, scoreGauge, segmented, statusBadge } from "../../components/widgets.js";
import { refreshCounts } from "../../main.js";
import { APPLICATION_STATUSES, appCompany, appTitle, options, validationText, withBusy } from "../_ops.js";

const QUEUE_STATUSES = new Set(["draft", "pending_approval", "needs_manual_action", "approved", "failed"]);

function openLogExternalModal() {
  return openModal({
    title: "Log external application",
    subtitle: "Track a role you applied to outside CareerBunker.",
    size: "md",
    view: {
      state: { saving: false, error: "" },
      render: (s) => html`<form data-submit="save" class="stack" novalidate>
        <div class="form-grid">
          <label class="field"><span class="field-label">Company<i class="req">*</i></span><input name="company" required maxlength="200" placeholder="e.g. Stripe" /></label>
          <label class="field"><span class="field-label">Role title<i class="req">*</i></span><input name="role_title" required maxlength="200" placeholder="e.g. Staff Backend Engineer" /></label>
          <label class="field full"><span class="field-label">Job posting URL</span><input type="url" name="job_url" placeholder="https://..." /></label>
          <label class="field"><span class="field-label">Status</span><select name="status">${options(["submitted", "interviewing", "offer", "accepted", "rejected", "withdrawn", "needs_manual_action"], "submitted")}</select></label>
          <label class="field"><span class="field-label">Submitted at</span><input type="datetime-local" name="submitted_at" value="${new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16)}" /></label>
          <label class="field"><span class="field-label">External ref / confirmation</span><input name="external_ref" maxlength="200" placeholder="Optional ID" /></label>
          <label class="field"><span class="field-label">Salary expectation</span><input name="salary_expectation" maxlength="120" placeholder="e.g. $165k base" /></label>
          <label class="field full"><span class="field-label">Notes</span><textarea name="notes" rows="3" placeholder="Referral contact, key details, follow-up reminder…"></textarea></label>
        </div>
        ${s.error ? html`<p class="field-error" role="alert">${s.error}</p>` : ""}
        <footer class="modal-foot">
          <button type="button" class="btn btn-ghost" data-action="cancel">Cancel</button>
          <button type="submit" class="${cx("btn btn-primary", s.saving && "loading")}">${icon("plus", { size: 15 })} Log application</button>
        </footer>
      </form>`,
      actions: {
        cancel(e, el, v) { v.close(null); },
        async save(e, form, data, v) {
          if (!data.company?.trim() || !data.role_title?.trim()) {
            return v.set({ error: "Company and role title are required." });
          }
          const body = {
            company: data.company.trim(),
            role_title: data.role_title.trim(),
            job_url: data.job_url?.trim() || "",
            status: data.status || "submitted",
            external_ref: data.external_ref?.trim() || "",
            salary_expectation: data.salary_expectation?.trim() || "",
            notes: data.notes?.trim() || "",
          };
          const iso = fromLocalInput(data.submitted_at);
          if (iso) body.submitted_at = iso;
          v.set({ saving: true, error: "" });
          try {
            const row = await api.post("/applications", body);
            toast("Application logged", "success");
            v.close(row);
          } catch (err) {
            v.set({ saving: false, error: validationText(err) });
          }
        },
      },
    },
  });
}

function findCardInColumns(columns, appId) {
  for (const col of columns) {
    const idx = col.items.findIndex((a) => a.id === appId);
    if (idx !== -1) return { col, idx, app: col.items[idx] };
  }
  return null;
}

export default function trackerPage({ query }) {
  const initialMode = query.view === "table" ? "table" : "board";
  return {
    state: {
      mode: initialMode,
      loading: true,
      error: null,
      columns: [],
      table: { items: [], total: 0, page: 1, page_size: 25, pages: 1 },
      filters: {
        q: query.q || "",
        status: query.status || "",
        mode: query.mode || "",
        sort: query.sort || "updated",
        page: Number(query.page) || 1,
      },
      dragId: null,
      dragOver: null,
    },

    init(view) {
      // Delegate HTML5 Drag & Drop once on container so morphing never drops or doubles listeners.
      const onDragStart = (e) => {
        const card = e.target.closest(".kanban-card[data-id]");
        if (!card) return;
        const id = card.dataset.id;
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", id);
        card.classList.add("dragging");
        view.state.dragId = id;
      };
      const onDragEnd = (e) => {
        e.target.closest(".kanban-card")?.classList.remove("dragging");
        view.el.querySelectorAll(".kanban-col.drag-over").forEach((c) => c.classList.remove("drag-over"));
        view.state.dragId = null;
      };
      const onDragOver = (e) => {
        const col = e.target.closest(".kanban-col[data-status]");
        if (!col || !view.state.dragId) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "move";
        view.el.querySelectorAll(".kanban-col.drag-over").forEach((c) => { if (c !== col) c.classList.remove("drag-over"); });
        col.classList.add("drag-over");
      };
      const onDragLeave = (e) => {
        const col = e.target.closest(".kanban-col[data-status]");
        if (col && !col.contains(e.relatedTarget)) col.classList.remove("drag-over");
      };
      const onDrop = async (e) => {
        const col = e.target.closest(".kanban-col[data-status]");
        if (!col) return;
        e.preventDefault();
        col.classList.remove("drag-over");
        const appId = e.dataTransfer.getData("text/plain") || view.state.dragId;
        const targetStatus = col.dataset.status;
        view.state.dragId = null;
        if (!appId || !targetStatus) return;
        await this.moveStatus(view, appId, targetStatus);
      };
      view._dnd = { onDragStart, onDragEnd, onDragOver, onDragLeave, onDrop };
      view.el.addEventListener("dragstart", onDragStart);
      view.el.addEventListener("dragend", onDragEnd);
      view.el.addEventListener("dragover", onDragOver);
      view.el.addEventListener("dragleave", onDragLeave);
      view.el.addEventListener("drop", onDrop);
      return this.load(view);
    },

    onDestroy(view) {
      if (!view._dnd) return;
      const { onDragStart, onDragEnd, onDragOver, onDragLeave, onDrop } = view._dnd;
      view.el.removeEventListener("dragstart", onDragStart);
      view.el.removeEventListener("dragend", onDragEnd);
      view.el.removeEventListener("dragover", onDragOver);
      view.el.removeEventListener("dragleave", onDragLeave);
      view.el.removeEventListener("drop", onDrop);
    },

    async load(view) {
      view.set({ loading: true, error: null });
      try {
        if (view.state.mode === "board") {
          const data = await api.get("/applications/pipeline");
          view.set({ loading: false, columns: data.columns || [] });
        } else {
          const f = view.state.filters;
          const data = await api.get("/applications", {
            q: f.q || undefined,
            status: f.status || undefined,
            mode: f.mode || undefined,
            sort: f.sort || "updated",
            page: f.page || 1,
            page_size: 25,
          });
          view.set({ loading: false, table: data });
        }
      } catch (err) {
        view.set({ loading: false, error: err });
      }
    },

    async moveStatus(view, appId, nextStatus) {
      const cols = view.state.columns;
      const found = findCardInColumns(cols, appId);
      if (!found || found.col.status === nextStatus) return;
      const prevStatus = found.col.status;
      const prevColumns = cols.map((c) => ({ ...c, items: [...c.items] }));

      // Optimistic move across columns.
      const nextColumns = cols.map((c) => ({ ...c, items: [...c.items] }));
      const src = nextColumns.find((c) => c.status === prevStatus);
      const dst = nextColumns.find((c) => c.status === nextStatus);
      if (!src || !dst) return;
      const [card] = src.items.splice(found.idx, 1);
      dst.items.unshift({ ...card, status: nextStatus });
      view.set({ columns: nextColumns });

      try {
        await api.patch(`/applications/${appId}`, { status: nextStatus });
        toast(`Moved to ${statusLabel(nextStatus)}`, "success", { timeout: 2400 });
        if (QUEUE_STATUSES.has(prevStatus) || QUEUE_STATUSES.has(nextStatus)) refreshCounts();
      } catch (err) {
        view.set({ columns: prevColumns });
        notifyError(err, "Could not update status");
      }
    },

    renderBoard(s) {
      const total = s.columns.reduce((sum, c) => sum + (c.items?.length || 0), 0);
      if (!s.columns.length) {
        return emptyState({
          iconName: "kanban",
          title: "Pipeline unavailable",
          message: "Log an external application or queue jobs from Discovery to populate your board.",
          action: html`<button type="button" class="btn btn-primary" data-action="logExternal">${icon("plus", { size: 15 })} Log application</button>`,
        });
      }
      const statuses = s.columns.map((c) => ({ value: c.status, label: c.label || statusLabel(c.status) }));
      return html`<div>
        ${total === 0 ? html`<div class="mb-4">${emptyState({
          iconName: "kanban",
          title: "No applications in your pipeline yet",
          message: "Submit applications from your queue, or log one you sent externally to start tracking stages.",
          action: html`<a class="btn btn-secondary" href="/app/queue">${icon("queue", { size: 15 })} Open queue</a>
            <button type="button" class="btn btn-primary" data-action="logExternal">${icon("plus", { size: 15 })} Log external application</button>`,
        })}</div>` : ""}
        <div class="tracker-kanban-wrap">
          <div class="tracker-kanban" role="region" aria-label="Application pipeline board">
            ${s.columns.map((col) => html`<section class="kanban-col" data-key="col-${col.status}" data-status="${col.status}" aria-label="${col.label || statusLabel(col.status)}">
              <header class="kanban-head">
                <span class="kanban-col-head-l"><i class="kanban-col-dot"></i><span>${col.label || statusLabel(col.status)}</span></span>
                <span class="kanban-count">${col.items.length}</span>
              </header>
              <div class="kanban-body">
                ${col.items.length === 0 ? html`<div class="kanban-empty">Drop here</div>` : col.items.map((app) => html`<article class="kanban-card" data-key="card-${app.id}" data-id="${app.id}" draggable="true">
                  <div class="kanban-card-top">
                    ${companyLogo(appCompany(app), app.job?.company_logo, 28)}
                    <div class="grow">
                      <div class="kanban-card-title"><a href="/app/applications/${app.id}">${appTitle(app)}</a></div>
                      <div class="kanban-card-company truncate">${appCompany(app)}</div>
                    </div>
                  </div>
                  <div class="kanban-card-meta">
                    ${app.match_score !== null && app.match_score !== undefined ? html`<span class="mono">${app.match_score}%</span>` : ""}
                    ${priorityBadge(app.priority)}
                    ${app.source || app.job?.source ? html`<span class="source-tag">${app.source || app.job?.source}</span>` : ""}
                  </div>
                  ${app.next_action ? html`<div class="tiny muted truncate" title="${app.next_action}">${icon("clock", { size: 11 })} ${app.next_action}${app.next_action_at ? ` · ${fmtDate(app.next_action_at, { month: "short", day: "numeric" })}` : ""}</div>` : ""}
                  <div class="kanban-card-foot">
                    <span class="tiny mono faint">${timeAgo(app.submitted_at || app.updated_at)}</span>
                    <select class="kanban-move-select" aria-label="Move ${appTitle(app)} to stage" data-change="cardMove" data-id="${app.id}">
                      ${statuses.map((st) => html`<option value="${st.value}" ${st.value === col.status ? "selected" : ""}>${st.label}</option>`)}
                    </select>
                  </div>
                </article>`)}
              </div>
            </section>`)}
          </div>
        </div>
      </div>`;
    },

    renderTable(s) {
      const f = s.filters;
      const rows = s.table.items || [];
      return html`<div>
        <div class="filters">
          <div class="search-input">
            ${icon("search", { size: 15 })}
            <input name="q" value="${f.q}" placeholder="Search role, company, notes…" aria-label="Search applications" data-input="filterSearch" />
          </div>
          <select name="status" aria-label="Filter by status" data-change="filterChange">
            <option value="">All statuses</option>
            ${options(APPLICATION_STATUSES, f.status)}
          </select>
          <select name="mode" aria-label="Filter by mode" data-change="filterChange">
            <option value="">All modes</option>
            ${options(["manual", "approval", "auto"], f.mode, titleCase)}
          </select>
          <select name="sort" aria-label="Sort applications" data-change="filterChange">
            ${options([
              { value: "updated", label: "Recently updated" },
              { value: "created", label: "Recently created" },
              { value: "score", label: "Match score" },
            ], f.sort)}
          </select>
        </div>

        ${!rows.length ? emptyState({
          iconName: "kanban",
          title: "No applications match",
          message: f.q || f.status || f.mode ? "Try clearing one of your filters." : "Start tracking by logging an external application or queueing a job.",
          action: f.q || f.status || f.mode
            ? html`<button type="button" class="btn btn-secondary" data-action="clearFilters">Clear filters</button>`
            : html`<button type="button" class="btn btn-primary" data-action="logExternal">${icon("plus", { size: 15 })} Log external application</button>`,
        }) : html`<div class="panel panel-flush">
          <div class="table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th>Role &amp; Company</th>
                  <th>Status</th>
                  <th>Score</th>
                  <th>Mode / Method</th>
                  <th>Documents</th>
                  <th>Next action</th>
                  <th>Updated</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                ${rows.map((app) => html`<tr data-key="tr-${app.id}">
                  <td>
                    <div class="row">
                      ${companyLogo(appCompany(app), app.job?.company_logo, 30)}
                      <div class="grow">
                        <div class="list-item-title"><a href="/app/applications/${app.id}" class="link">${appTitle(app)}</a></div>
                        <div class="list-item-sub">${appCompany(app)}${app.source ? ` · ${app.source}` : ""}</div>
                      </div>
                    </div>
                  </td>
                  <td>${statusBadge(app.status)}</td>
                  <td>${app.match_score !== null && app.match_score !== undefined ? scoreGauge(app.match_score, { size: "sm" }) : html`<span class="faint">—</span>`}</td>
                  <td>
                    <div class="stack-sm">
                      <span class="tiny mono">${titleCase(app.mode || "manual")} · ${titleCase(app.submission_method || "handoff")}</span>
                    </div>
                  </td>
                  <td class="tiny">
                    ${app.resume ? html`<div>${icon("file", { size: 12 })} ${app.resume.title}</div>` : html`<div class="faint">No resume</div>`}
                    ${app.cover_letter ? html`<div class="muted">${icon("mail", { size: 12 })} ${app.cover_letter.title}</div>` : ""}
                  </td>
                  <td class="small">
                    ${app.next_action ? html`<div>${app.next_action}</div>` : html`<span class="faint">—</span>`}
                    ${app.next_action_at ? html`<div class="tiny mono muted">${fmtDate(app.next_action_at)}</div>` : ""}
                  </td>
                  <td><span class="ops-time">${timeAgo(app.updated_at || app.created_at)}</span></td>
                  <td>
                    <div class="row-end">
                      <a class="icon-btn sm" href="/app/applications/${app.id}" title="Open application" aria-label="Open application">${icon("arrowRight", { size: 15 })}</a>
                      <button type="button" class="icon-btn sm danger" data-action="remove" data-id="${app.id}" title="Delete application" aria-label="Delete application">${icon("trash", { size: 14 })}</button>
                    </div>
                  </td>
                </tr>`)}
              </tbody>
            </table>
          </div>
          <div class="panel-body">${pagination(s.table, "page")}</div>
        </div>`}
      </div>`;
    },

    render(s) {
      return html`<div>
        ${pageHeader({
          code: "OPS-02 · PIPELINE",
          title: "Application Tracker",
          description: "Track every application from submission through interviews and offers. Drag cards across stages or switch to the filterable table.",
          actions: html`
            ${segmented([{ key: "board", label: "Board" }, { key: "table", label: "Table" }], s.mode, "switchMode")}
            <button type="button" class="btn btn-secondary" data-action="reload">${icon("refresh", { size: 15 })}</button>
            <button type="button" class="btn btn-primary" data-action="logExternal">${icon("plus", { size: 15 })} Log external</button>
          `,
        })}
        ${s.loading ? loading(s.mode === "board" ? "Loading pipeline" : "Loading applications") : s.error ? errorState(s.error) : s.mode === "board" ? this.renderBoard(s) : this.renderTable(s)}
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.load(v),
      switchMode(e, el, v) {
        const mode = el.dataset.value === "table" ? "table" : "board";
        if (v.state.mode === mode) return;
        setQuery({ view: mode === "table" ? "table" : "" });
        v.set({ mode });
        v.load(v);
      },
      async cardMove(e, el, v) {
        await v.moveStatus(v, el.dataset.id, el.value);
      },
      filterSearch(e, el, v) {
        const q = el.value.trim();
        v.set({ filters: { ...v.state.filters, q, page: 1 } });
        setQuery({ q });
        v.load(v);
      },
      filterChange(e, el, v) {
        const key = el.name;
        const val = el.value;
        v.set({ filters: { ...v.state.filters, [key]: val, page: 1 } });
        setQuery({ [key]: val });
        v.load(v);
      },
      clearFilters(e, el, v) {
        v.set({ filters: { q: "", status: "", mode: "", sort: "updated", page: 1 } });
        setQuery({ q: "", status: "", mode: "", sort: "", page: "" });
        v.load(v);
      },
      page(e, el, v) {
        const page = Number(el.dataset.value) || 1;
        v.set({ filters: { ...v.state.filters, page } });
        v.load(v);
      },
      async logExternal(e, el, v) {
        const created = await openLogExternalModal();
        if (created) {
          await v.load(v);
          refreshCounts();
        }
      },
      async remove(e, el, v) {
        const ok = await confirmDialog({
          title: "Delete this application?",
          message: "All attached timeline events, interviews, and offers for this application will also be removed.",
          confirmLabel: "Delete",
          danger: true,
        });
        if (!ok) return;
        await withBusy(el, async () => {
          try {
            await api.del(`/applications/${el.dataset.id}`);
            toast("Application deleted", "success");
            await v.load(v);
            refreshCounts();
          } catch (err) {
            notifyError(err, "Could not delete application");
          }
        });
      },
    },
  };
}
