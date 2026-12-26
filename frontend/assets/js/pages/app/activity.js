// Activity Logs — user-scoped telemetry stream with filters, JSON expansion & auto-refresh.
import { api } from "../../lib/api.js";
import { attr, cx, html } from "../../lib/dom.js";
import { fmtDateTime, titleCase } from "../../lib/format.js";
import { setQuery } from "../../lib/router.js";
import { icon } from "../../components/icons.js";
import { badge, emptyState, errorState, loading, pageHeader, pagination } from "../../components/widgets.js";
import { jsonBlock, levelBadge, options, timeCell } from "../_ops.js";

export default function activityPage({ query }) {
  return {
    state: {
      loading: true,
      error: null,
      categories: [],
      data: { items: [], total: 0, page: 1, pages: 1 },
      filters: {
        category: query.category || "",
        level: query.level || "",
        q: query.q || "",
        run_id: query.run_id || "",
        page: Number(query.page) || 1,
      },
      expanded: [],
      autoRefresh: false,
    },

    init(view) {
      this._timer = null;
      return this.bootstrap(view);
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

    async bootstrap(view) {
      try {
        const cats = await api.get("/activity/categories").catch(() => ({ items: [] }));
        view.set({ categories: cats.items || [] });
      } catch { /* optional */ }
      await this.load(view);
    },

    async load(view, { silent = false } = {}) {
      if (!silent) view.set({ loading: !view.state.data.items.length, error: null });
      const f = view.state.filters;
      try {
        const data = await api.get("/activity", {
          category: f.category || undefined,
          level: f.level || undefined,
          q: f.q || undefined,
          run_id: f.run_id || undefined,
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
      const hasFilters = !!(f.category || f.level || f.q || f.run_id);

      return html`<div>
        ${pageHeader({
          code: "SYS-04 · TELEMETRY",
          title: "Activity Logs",
          description: "Inspect every discovery scan, match pass, verification check, submission event, and account action.",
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
            <input name="q" value="${f.q}" placeholder="Search message or action…" aria-label="Search activity logs" data-input="search" />
          </div>
          <select name="category" aria-label="Filter by category" data-change="filterChange">
            <option value="">All categories</option>
            ${options(s.categories, f.category, titleCase)}
          </select>
          <select name="level" aria-label="Filter by level" data-change="filterChange">
            <option value="">All levels</option>
            ${options(["debug", "info", "warning", "error"], f.level, titleCase)}
          </select>
          <input name="run_id" value="${f.run_id}" placeholder="Filter by run ID…" aria-label="Filter by run ID" data-input="filterRunId" style="width:190px" />
          ${hasFilters ? html`<button type="button" class="btn btn-ghost btn-sm" data-action="clearFilters">${icon("x", { size: 13 })} Clear</button>` : ""}
        </div>

        ${s.loading ? loading("Loading logs") : s.error ? errorState(s.error) : items.length === 0 ? emptyState({
          iconName: "log",
          title: "No activity records found",
          message: hasFilters ? "Try broadening or clearing your filters." : "Events will appear here as you and autopilot work.",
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
                  <th>Action</th>
                  <th>Message</th>
                  <th>Actor</th>
                </tr>
              </thead>
              <tbody>
                ${items.map((row) => {
                  const open = expandedSet.has(row.id);
                  return [
                    html`<tr class="${cx("act-row", open && "expanded")}" data-key="ar-${row.id}">
                      <td>
                        <button type="button" class="icon-btn sm" data-action="toggleRow" data-id="${row.id}" aria-expanded="${open}" aria-label="${open ? "Collapse" : "Expand"} log details">
                          ${icon(open ? "chevronDown" : "chevronRight", { size: 14 })}
                        </button>
                      </td>
                      <td>${timeCell(row.created_at)}</td>
                      <td>${levelBadge(row.level)}</td>
                      <td>${badge(titleCase(row.category), "outline")}</td>
                      <td class="mono small nowrap">${row.action}</td>
                      <td class="small text-2">${row.message || html`<span class="faint">—</span>`}</td>
                      <td class="tiny mono muted">${row.actor || "system"}</td>
                    </tr>`,
                    open ? html`<tr class="act-expand-row" data-key="ae-${row.id}">
                      <td colspan="7">
                        <div class="act-detail">
                          <div class="act-meta-grid">
                            <span><b>Timestamp:</b> ${fmtDateTime(row.created_at)}</span>
                            <span><b>ID:</b> ${row.id}</span>
                            ${row.entity_type ? html`<span><b>Entity:</b> ${row.entity_type}${row.entity_id ? ` · ${row.entity_id}` : ""}</span>` : ""}
                            ${row.run_id ? html`<span><b>Run ID:</b> <button type="button" class="link mono" data-action="pickRun" data-value="${row.run_id}">${row.run_id}</button></span>` : ""}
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
        const q = el.value.trim();
        v.set({ filters: { ...v.state.filters, q, page: 1 } });
        setQuery({ q });
        v.load(v);
      },
      filterRunId(e, el, v) {
        const run_id = el.value.trim();
        v.set({ filters: { ...v.state.filters, run_id, page: 1 } });
        setQuery({ run_id });
        v.load(v);
      },
      filterChange(e, el, v) {
        v.set({ filters: { ...v.state.filters, [el.name]: el.value, page: 1 } });
        setQuery({ [el.name]: el.value });
        v.load(v);
      },
      pickRun(e, el, v) {
        const run_id = el.dataset.value;
        v.set({ filters: { ...v.state.filters, run_id, page: 1 } });
        setQuery({ run_id });
        v.load(v);
      },
      clearFilters(e, el, v) {
        v.set({ filters: { category: "", level: "", q: "", run_id: "", page: 1 } });
        setQuery({ category: "", level: "", q: "", run_id: "", page: "" });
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
