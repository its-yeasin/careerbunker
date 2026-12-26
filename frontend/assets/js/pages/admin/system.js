// Admin Workers & Queue — tasks table, runs table, worker heartbeat & maintenance actions.
import { api } from "../../lib/api.js";
import { cx, html } from "../../lib/dom.js";
import { num, timeAgo, titleCase } from "../../lib/format.js";
import { confirmDialog, notifyError, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import { badge, errorState, loading, pageHeader, pagination, panel, statusBadge, tabs } from "../../components/widgets.js";
import { callout, durationLabel, jsonBlock, options, statChips, timeCell, withBusy } from "../_ops.js";

const MAINT_ACTIONS = [
  { key: "run_scheduler_tick", title: "Run scheduler tick", icon: "play", desc: "Manually trigger the scheduler to enqueue due discoveries, digests, and reminders.", danger: false },
  { key: "purge_tasks", title: "Purge completed tasks", icon: "trash", desc: "Clear old succeeded and cancelled task records from the queue table.", danger: true },
  { key: "cleanup", title: "Run cleanup", icon: "refresh", desc: "Prune expired auth sessions, rate-limit windows, stale locks, and temporary artifacts.", danger: false },
  { key: "reindex_fingerprints", title: "Reindex job fingerprints", icon: "database", desc: "Recompute deduplication fingerprints across indexed job postings.", danger: false },
];

export default function adminSystemPage() {
  return {
    state: {
      tab: "tasks",
      loading: true,
      error: null,
      overview: null,
      tasks: { items: [], total: 0, page: 1, pages: 1 },
      runs: { items: [], total: 0, page: 1, pages: 1 },
      taskFilters: { status: "", kind: "", page: 1 },
      runFilters: { status: "", kind: "", page: 1 },
      expandedTask: [],
      lastMaintResult: null,
    },

    init(view) {
      return this.loadAll(view);
    },

    async loadAll(view) {
      view.set({ loading: !view.state.overview, error: null });
      try {
        const tf = view.state.taskFilters;
        const rf = view.state.runFilters;
        const [overview, tasks, runs] = await Promise.all([
          api.get("/admin/overview"),
          api.get("/admin/tasks", { status: tf.status || undefined, kind: tf.kind || undefined, page: tf.page || 1, page_size: 25 }),
          api.get("/admin/runs", { status: rf.status || undefined, kind: rf.kind || undefined, page: rf.page || 1, page_size: 25 }),
        ]);
        view.set({ loading: false, overview, tasks, runs });
      } catch (err) {
        view.set({ loading: false, error: err });
      }
    },

    async loadTasks(view) {
      const tf = view.state.taskFilters;
      try {
        const tasks = await api.get("/admin/tasks", { status: tf.status || undefined, kind: tf.kind || undefined, page: tf.page || 1, page_size: 25 });
        view.set({ tasks });
      } catch (err) { notifyError(err); }
    },

    async loadRuns(view) {
      const rf = view.state.runFilters;
      try {
        const runs = await api.get("/admin/runs", { status: rf.status || undefined, kind: rf.kind || undefined, page: rf.page || 1, page_size: 25 });
        view.set({ runs });
      } catch (err) { notifyError(err); }
    },

    renderTasks(s) {
      const items = s.tasks.items || [];
      const expanded = new Set(s.expandedTask);
      return html`<div class="panel panel-flush">
        <div class="panel-head" style="flex-wrap:wrap">
          <div class="row row-wrap">
            <select name="status" aria-label="Filter tasks by status" data-change="taskFilter" style="width:auto;min-width:140px">
              <option value="">All statuses</option>
              ${options(["queued", "running", "succeeded", "failed", "dead"], s.taskFilters.status, titleCase)}
            </select>
            <input name="kind" value="${s.taskFilters.kind}" placeholder="Filter by task kind…" aria-label="Filter tasks by kind" data-input="taskKind" style="width:200px" />
          </div>
          <button type="button" class="btn btn-ghost btn-sm" data-action="reloadTasks">${icon("refresh", { size: 14 })} Refresh</button>
        </div>
        <div class="table-wrap">
          <table class="table">
            <thead>
              <tr>
                <th style="width:34px"></th>
                <th>Kind</th>
                <th>Status</th>
                <th>Attempts</th>
                <th>Run at</th>
                <th>Locked by</th>
                <th>Error</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              ${items.length === 0
                ? html`<tr><td colspan="8" class="muted" style="text-align:center;padding:28px">No tasks found for this filter.</td></tr>`
                : items.map((t) => {
                  const open = expanded.has(t.id);
                  return [
                    html`<tr data-key="tk-${t.id}" class="${cx("act-row", open && "expanded")}">
                      <td><button type="button" class="icon-btn sm" data-action="toggleTask" data-id="${t.id}" aria-expanded="${open}" aria-label="Toggle payload">${icon(open ? "chevronDown" : "chevronRight", { size: 14 })}</button></td>
                      <td class="mono small"><b>${t.kind}</b></td>
                      <td>${statusBadge(t.status)}</td>
                      <td class="mono small">${t.attempts ?? 0} / ${t.max_attempts ?? 3}</td>
                      <td>${timeCell(t.run_at)}</td>
                      <td class="tiny mono muted">${t.locked_by || html`<span class="faint">—</span>`}</td>
                      <td class="tiny danger">${t.last_error ? html`<span class="clamp-2">${t.last_error}</span>` : html`<span class="faint">—</span>`}</td>
                      <td>
                        <div class="row-end">
                          ${["failed", "dead"].includes(t.status) ? html`<button type="button" class="btn btn-secondary btn-xs" data-action="retryTask" data-id="${t.id}">${icon("refresh", { size: 12 })} Retry</button>` : ""}
                          <button type="button" class="icon-btn sm danger" data-action="deleteTask" data-id="${t.id}" title="Delete task" aria-label="Delete task">${icon("trash", { size: 13 })}</button>
                        </div>
                      </td>
                    </tr>`,
                    open ? html`<tr class="act-expand-row" data-key="tke-${t.id}">
                      <td colspan="8">
                        <div class="act-detail">
                          <div class="act-meta-grid">
                            <span><b>ID:</b> ${t.id}</span>
                            ${t.user_id ? html`<span><b>User:</b> ${t.user_id}</span>` : ""}
                            ${t.dedupe_key ? html`<span><b>Dedupe:</b> ${t.dedupe_key}</span>` : ""}
                            ${t.finished_at ? html`<span><b>Finished:</b> ${timeAgo(t.finished_at)}</span>` : ""}
                          </div>
                          ${jsonBlock({ payload: t.payload, last_error: t.last_error })}
                        </div>
                      </td>
                    </tr>` : "",
                  ];
                })}
            </tbody>
          </table>
        </div>
        <div class="panel-body">${pagination(s.tasks, "taskPage")}</div>
      </div>`;
    },

    renderRuns(s) {
      const items = s.runs.items || [];
      return html`<div class="panel panel-flush">
        <div class="panel-head" style="flex-wrap:wrap">
          <div class="row row-wrap">
            <select name="kind" aria-label="Filter runs by kind" data-change="runFilter" style="width:auto;min-width:140px">
              <option value="">All kinds</option>
              ${options(["discovery", "matching", "apply", "digest", "maintenance", "reminders", "import"], s.runFilters.kind, titleCase)}
            </select>
            <select name="status" aria-label="Filter runs by status" data-change="runFilter" style="width:auto;min-width:140px">
              <option value="">All statuses</option>
              ${options(["running", "succeeded", "partial", "failed"], s.runFilters.status, titleCase)}
            </select>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" data-action="reloadRuns">${icon("refresh", { size: 14 })} Refresh</button>
        </div>
        <div class="table-wrap">
          <table class="table">
            <thead>
              <tr>
                <th>Kind</th>
                <th>Scope</th>
                <th>Trigger</th>
                <th>Status</th>
                <th>Started</th>
                <th>Duration</th>
                <th>Stats</th>
                <th>Error</th>
              </tr>
            </thead>
            <tbody>
              ${items.length === 0
                ? html`<tr><td colspan="8" class="muted" style="text-align:center;padding:28px">No runs found.</td></tr>`
                : items.map((r) => html`<tr data-key="arun-${r.id}">
                  <td class="mono small"><b>${titleCase(r.kind)}</b></td>
                  <td class="tiny mono muted">${r.user_id ? r.user_id.slice(0, 8) + "…" : "global"}</td>
                  <td class="tiny mono muted">${titleCase(r.trigger || "schedule")}</td>
                  <td>${statusBadge(r.status)}</td>
                  <td>${timeCell(r.started_at)}</td>
                  <td class="mono small">${durationLabel(r.duration_ms)}</td>
                  <td>${statChips(r.stats)}</td>
                  <td class="tiny danger">${r.error ? html`<span class="clamp-2">${r.error}</span>` : html`<span class="faint">—</span>`}</td>
                </tr>`)}
            </tbody>
          </table>
        </div>
        <div class="panel-body">${pagination(s.runs, "runPage")}</div>
      </div>`;
    },

    renderMaint(s) {
      return html`<div class="stack">
        ${s.lastMaintResult ? callout("success", "checkCircle", html`<div>
          <strong>Last maintenance action: <code>${s.lastMaintResult.action}</code></strong>
          <div class="mt-2">${jsonBlock(s.lastMaintResult.result)}</div>
        </div>`) : ""}
        <div class="admin-maint-grid">
          ${MAINT_ACTIONS.map((m) => html`<article class="admin-maint-card" data-key="mn-${m.key}">
            <div class="row">${icon(m.icon, { size: 16 })} <strong>${m.title}</strong></div>
            <p class="small muted mt-0">${m.desc}</p>
            <footer>
              <button type="button" class="${cx("btn btn-sm", m.danger ? "btn-danger" : "btn-secondary")}" data-action="maintenance" data-key-name="${m.key}">
                ${m.title}
              </button>
            </footer>
          </article>`)}
        </div>
      </div>`;
    },

    render(s) {
      const worker = s.overview?.worker || {};
      const tCounts = s.overview?.tasks || {};

      return html`<div>
        ${pageHeader({
          code: "ADM-03 · INFRASTRUCTURE",
          title: "Workers & Queue",
          description: "Monitor background task workers, retry or prune failed jobs, inspect global runs, and execute maintenance routines.",
          actions: html`<button type="button" class="btn btn-secondary" data-action="reload">${icon("refresh", { size: 15 })} Refresh all</button>`,
        })}

        ${!s.loading && !s.error ? html`<div class="${cx("admin-heartbeat", worker.alive ? "alive" : "stale")}">
          <div class="admin-heartbeat-id">
            ${worker.alive ? html`<i class="live-dot"></i>` : html`<i class="admin-dead-dot"></i>`}
            <div>
              <strong>${worker.alive ? "Worker alive" : "Worker offline / stale"}</strong>
              <div class="tiny mono muted">Last heartbeat: ${worker.last_heartbeat ? timeAgo(worker.last_heartbeat) : "Never"}</div>
            </div>
          </div>
          <div class="row row-wrap">
            ${badge(`Queued ${num(tCounts.queued || 0)}`, "neutral")}
            ${badge(`Running ${num(tCounts.running || 0)}`, "info")}
            ${badge(`Failed ${num(tCounts.failed || 0)}`, tCounts.failed ? "warning" : "success")}
            ${badge(`Dead ${num(tCounts.dead || 0)}`, tCounts.dead ? "danger" : "success")}
          </div>
        </div>` : ""}

        ${tabs([
          { key: "tasks", label: "Tasks", count: s.tasks.total ?? 0 },
          { key: "runs", label: "Automation Runs", count: s.runs.total ?? 0 },
          { key: "maintenance", label: "Maintenance" },
        ], s.tab, "tab")}

        ${s.loading ? loading("Loading queue telemetry") : s.error ? errorState(s.error)
          : s.tab === "runs" ? this.renderRuns(s)
          : s.tab === "maintenance" ? this.renderMaint(s)
          : this.renderTasks(s)}
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.loadAll(v),
      reloadTasks: (e, el, v) => v.loadTasks(v),
      reloadRuns: (e, el, v) => v.loadRuns(v),
      tab: (e, el, v) => v.set({ tab: el.dataset.value }),
      taskFilter(e, el, v) {
        v.set({ taskFilters: { ...v.state.taskFilters, [el.name]: el.value, page: 1 } });
        v.loadTasks(v);
      },
      taskKind(e, el, v) {
        v.set({ taskFilters: { ...v.state.taskFilters, kind: el.value.trim(), page: 1 } });
        v.loadTasks(v);
      },
      taskPage(e, el, v) {
        v.set({ taskFilters: { ...v.state.taskFilters, page: Number(el.dataset.value) || 1 } });
        v.loadTasks(v);
      },
      toggleTask(e, el, v) {
        const id = el.dataset.id;
        const set = new Set(v.state.expandedTask);
        if (set.has(id)) set.delete(id); else set.add(id);
        v.set({ expandedTask: Array.from(set) });
      },
      async retryTask(e, el, v) {
        await withBusy(el, async () => {
          try {
            await api.post(`/admin/tasks/${el.dataset.id}/retry`);
            toast("Task re-queued", "success");
            await v.loadTasks(v);
          } catch (err) { notifyError(err, "Could not retry task"); }
        });
      },
      async deleteTask(e, el, v) {
        const ok = await confirmDialog({ title: "Delete task?", message: "Removes this task record from the queue.", confirmLabel: "Delete", danger: true });
        if (!ok) return;
        await withBusy(el, async () => {
          try {
            await api.del(`/admin/tasks/${el.dataset.id}`);
            toast("Task deleted", "info");
            await v.loadTasks(v);
          } catch (err) { notifyError(err, "Could not delete task"); }
        });
      },
      runFilter(e, el, v) {
        v.set({ runFilters: { ...v.state.runFilters, [el.name]: el.value, page: 1 } });
        v.loadRuns(v);
      },
      runPage(e, el, v) {
        v.set({ runFilters: { ...v.state.runFilters, page: Number(el.dataset.value) || 1 } });
        v.loadRuns(v);
      },
      async maintenance(e, el, v) {
        const action = el.dataset.keyName;
        const meta = MAINT_ACTIONS.find((m) => m.key === action);
        if (meta?.danger) {
          const ok = await confirmDialog({
            title: `${meta.title}?`,
            message: meta.desc,
            confirmLabel: "Run maintenance",
            danger: true,
          });
          if (!ok) return;
        }
        await withBusy(el, async () => {
          try {
            const res = await api.post("/admin/maintenance", { action });
            toast(`${meta?.title || action} finished`, "success");
            v.set({ lastMaintResult: { action, result: res?.result ?? res } });
            await v.loadAll(v);
          } catch (err) {
            notifyError(err, "Maintenance action failed");
          }
        });
      },
    },
  };
}
