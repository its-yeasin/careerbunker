// Admin Audit Log — global cross-tenant activity stream.
import { api } from "../../lib/api.js";
import { cx, html } from "../../lib/dom.js";
import { fmtDateTime, titleCase } from "../../lib/format.js";
import { icon } from "../../components/icons.js";
import { badge, emptyState, errorState, loading, pageHeader, pagination } from "../../components/widgets.js";
import { jsonBlock, levelBadge, options, timeCell } from "../_ops.js";

const CATEGORIES = ["auth", "discovery", "matching", "application", "automation", "profile", "document", "admin", "error", "notification", "integration"];

export default function adminActivityPage({ query }) {
  return {
    state: {
      loading: true,
      error: null,
      data: { items: [], total: 0, page: 1, pages: 1 },
      filters: {
        category: query.category || "",
        level: query.level || "",
        user_id: query.user_id || "",
        q: query.q || "",
        page: Number(query.page) || 1,
      },
      expanded: [],
      autoRefresh: false,
    },

    init(view) {
      this._timer = null;
      return this.load(view);
    },

    onDestroy() {
      clearInterval(this._timer);
      this._timer = null;
    },

    syncTimer(view) {
      clearInterval(this._timer);
      this._timer = null;
      if (view.state.autoRefresh) {
        this._timer = setInterval(() => {
          if (!document.hidden) this.load(view, { silent: true });
        }, 10000);
      }
    },

    async load(view, { silent = false } = {}) {
      if (!silent) view.set({ loading: !view.state.data.items.length, error: null });
      const f = view.state.filters;
      try {
        const data = await api.get("/admin/activity", {
          category: f.category || undefined,
          level: f.level || undefined,
          user_id: f.user_id || undefined,
          q: f.q || undefined,
          page: f.page || 1,
          page_size: 25,
        });
        view.set({ loading: false, data });
      } catch (err) {
        if (!silent) view.set({ loading: false, error: err });
      }
    },

    render(s) {
      const f = s.filters;
      const items = s.data.items || [];
      const expandedSet = new Set(s.expanded);
      const hasFilters = !!(f.category || f.level || f.user_id || f.q);

      return html`<div>
        ${pageHeader({
          code: "ADM-05 · AUDIT",
          title: "Global Audit Log",
          description: "Cross-tenant record of security events, administrative edits, worker errors, and automation activity.",
          actions: html`
            <button type="button" class="${cx("act-live", s.autoRefresh && "on")}" data-action="toggleLive" aria-pressed="${s.autoRefresh}">
              ${s.autoRefresh ? html`<i class="live-dot"></i>` : icon("refresh", { size: 13 })}
              <span>${s.autoRefresh ? "Live · 10s" : "Auto-refresh"}</span>
            </button>
            <button type="button" class="btn btn-secondary" data-action="reload">${icon("refresh", { size: 15 })} Refresh</button>
          `,
        })}

        <div class="filters">
          <div class="search-input">
            ${icon("search", { size: 15 })}
            <input name="q" value="${f.q}" placeholder="Search message or action…" aria-label="Search audit log" data-input="search" />
          </div>
          <select name="category" aria-label="Filter by category" data-change="filterChange">
            <option value="">All categories</option>
            ${options(CATEGORIES, f.category, titleCase)}
          </select>
          <select name="level" aria-label="Filter by level" data-change="filterChange">
            <option value="">All levels</option>
            ${options(["debug", "info", "warning", "error"], f.level, titleCase)}
          </select>
          <input name="user_id" value="${f.user_id}" placeholder="Filter by user ID…" aria-label="Filter by user ID" data-input="filterUser" style="width:190px" />
          ${hasFilters ? html`<button type="button" class="btn btn-ghost btn-sm" data-action="clearFilters">${icon("x", { size: 13 })} Clear</button>` : ""}
        </div>

        ${s.loading ? loading("Loading audit log") : s.error ? errorState(s.error) : items.length === 0 ? emptyState({
          iconName: "log",
          title: "No audit events match",
          action: hasFilters ? html`<button type="button" class="btn btn-secondary" data-action="clearFilters">Clear filters</button>` : "",
        }) : html`<div class="panel panel-flush">
          <div class="table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th style="width:36px"></th>
                  <th>Time</th>
                  <th>Level</th>
                  <th>Category</th>
                  <th>User</th>
                  <th>Action</th>
                  <th>Message</th>
                  <th>Actor</th>
                </tr>
              </thead>
              <tbody>
                ${items.map((row) => {
                  const open = expandedSet.has(row.id);
                  return [
                    html`<tr class="${cx("act-row", open && "expanded")}" data-key="ga-${row.id}">
                      <td>
                        <button type="button" class="icon-btn sm" data-action="toggleRow" data-id="${row.id}" aria-expanded="${open}" aria-label="Expand audit event">
                          ${icon(open ? "chevronDown" : "chevronRight", { size: 14 })}
                        </button>
                      </td>
                      <td>${timeCell(row.created_at)}</td>
                      <td>${levelBadge(row.level)}</td>
                      <td>${badge(titleCase(row.category), "outline")}</td>
                      <td class="tiny mono">
                        ${row.user_id
                          ? html`<button type="button" class="link mono" data-action="pickUser" data-value="${row.user_id}" title="${row.user_id}">${row.user_id.slice(0, 8)}…</button>`
                          : html`<span class="faint">system</span>`}
                      </td>
                      <td class="mono small nowrap">${row.action}</td>
                      <td class="small text-2">${row.message || html`<span class="faint">—</span>`}</td>
                      <td class="tiny mono muted">${row.actor || "system"}</td>
                    </tr>`,
                    open ? html`<tr class="act-expand-row" data-key="gae-${row.id}">
                      <td colspan="8">
                        <div class="act-detail">
                          <div class="act-meta-grid">
                            <span><b>Timestamp:</b> ${fmtDateTime(row.created_at)}</span>
                            <span><b>Event ID:</b> ${row.id}</span>
                            ${row.user_id ? html`<span><b>User ID:</b> ${row.user_id}</span>` : ""}
                            ${row.entity_type ? html`<span><b>Entity:</b> ${row.entity_type}${row.entity_id ? ` · ${row.entity_id}` : ""}</span>` : ""}
                            ${row.run_id ? html`<span><b>Run ID:</b> ${row.run_id}</span>` : ""}
                          </div>
                          ${jsonBlock(row.data)}
                        </div>
                      </td>
                    </tr>` : "",
                  ];
                })}
              </tbody>
            </table>
          </div>
          <div class="panel-body">${pagination(s.data, "page")}</div>
        </div>`}
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.load(v),
      toggleLive(e, el, v) {
        v.set({ autoRefresh: !v.state.autoRefresh });
        v.syncTimer(v);
      },
      search(e, el, v) {
        v.set({ filters: { ...v.state.filters, q: el.value.trim(), page: 1 } });
        v.load(v);
      },
      filterUser(e, el, v) {
        v.set({ filters: { ...v.state.filters, user_id: el.value.trim(), page: 1 } });
        v.load(v);
      },
      pickUser(e, el, v) {
        v.set({ filters: { ...v.state.filters, user_id: el.dataset.value, page: 1 } });
        v.load(v);
      },
      filterChange(e, el, v) {
        v.set({ filters: { ...v.state.filters, [el.name]: el.value, page: 1 } });
        v.load(v);
      },
      clearFilters(e, el, v) {
        v.set({ filters: { category: "", level: "", user_id: "", q: "", page: 1 } });
        v.load(v);
      },
      page(e, el, v) {
        v.set({ filters: { ...v.state.filters, page: Number(el.dataset.value) || 1 } });
        v.load(v);
      },
      toggleRow(e, el, v) {
        const id = el.dataset.id;
        const set = new Set(v.state.expanded);
        if (set.has(id)) set.delete(id); else set.add(id);
        v.set({ expanded: Array.from(set) });
      },
    },
  };
}
