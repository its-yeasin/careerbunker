// Admin Overview — platform telemetry, worker heartbeat, signups trend & system health.
import { api } from "../../lib/api.js";
import { cx, html } from "../../lib/dom.js";
import { fmtDate, num, timeAgo, titleCase } from "../../lib/format.js";
import { icon } from "../../components/icons.js";
import { badge, barChart, errorState, hbars, keyValue, loading, pageHeader, panel, statCard } from "../../components/widgets.js";

export default function adminOverviewPage() {
  return {
    state: { loading: true, error: null, data: null },

    init(view) {
      return this.load(view);
    },

    async load(view) {
      view.set({ loading: !view.state.data, error: null });
      try {
        const data = await api.get("/admin/overview");
        view.set({ loading: false, data });
      } catch (err) {
        view.set({ loading: false, error: err });
      }
    },

    render(s) {
      if (s.loading) return loading("Loading platform telemetry");
      if (s.error) return errorState(s.error);
      const d = s.data || {};
      const users = d.users || {};
      const jobs = d.jobs || {};
      const apps = d.applications || {};
      const tasks = d.tasks || {};
      const runs = d.runs_24h || {};
      const worker = d.worker || {};
      const sys = d.system || {};
      const ai = sys.ai || {};
      const byPlan = users.by_plan || {};

      const trendData = (d.signups_trend || []).map((p) => ({
        label: fmtDate(p.date, { month: "numeric", day: "numeric" }),
        value: p.count || 0,
      }));

      const planBars = Object.entries(byPlan).map(([k, v]) => ({
        label: titleCase(k),
        value: v || 0,
        tone: k === "team" ? "accent" : k === "pro" ? "success" : "neutral",
      }));

      const taskBacklog = (tasks.queued || 0) + (tasks.running || 0);
      const taskFailures = (tasks.failed || 0) + (tasks.dead || 0);

      return html`<div>
        ${pageHeader({
          code: "ADM-01 · COMMAND",
          title: "Admin Overview",
          description: "Platform-wide user adoption, ingestion health, background worker heartbeat, and runtime configuration.",
          actions: html`
            <button type="button" class="btn btn-secondary" data-action="reload">${icon("refresh", { size: 15 })} Refresh</button>
            <a class="btn btn-primary" href="/admin/system">${icon("server", { size: 15 })} Workers &amp; Queue</a>
          `,
        })}

        <div class="${cx("admin-heartbeat", worker.alive ? "alive" : "stale")}">
          <div class="admin-heartbeat-id">
            ${worker.alive ? html`<i class="live-dot"></i>` : html`<i class="admin-dead-dot"></i>`}
            <div>
              <strong>${worker.alive ? "Background worker online" : "Worker heartbeat stale or missing"}</strong>
              <div class="tiny mono muted">
                Last heartbeat: ${worker.last_heartbeat ? timeAgo(worker.last_heartbeat) : "Never recorded"}
                ${worker.worker_id ? ` · ${worker.worker_id}` : ""}
              </div>
            </div>
          </div>
          <div class="row row-wrap">
            ${badge(`Queued: ${num(tasks.queued || 0)}`, "neutral")}
            ${badge(`Running: ${num(tasks.running || 0)}`, "info")}
            ${badge(`Failed/Dead: ${num(taskFailures)}`, taskFailures ? "danger" : "success")}
            <a class="ops-fix" href="/admin/system">Inspect queue ${icon("arrowRight", { size: 12 })}</a>
          </div>
        </div>

        <div class="stats">
          ${statCard({ label: "Total users", value: num(users.total), delta: users.new_7d ? `+${num(users.new_7d)}` : "", hint: `${num(users.active || 0)} active · 7d signups`, iconName: "users", href: "/admin/users" })}
          ${statCard({ label: "Jobs indexed", value: num(jobs.total), delta: jobs.new_24h ? `+${num(jobs.new_24h)}` : "", hint: `${num(jobs.active || 0)} active · 24h new`, iconName: "radar", href: "/admin/sources" })}
          ${statCard({ label: "Applications", value: num(apps.total), delta: apps.submitted_7d ? `+${num(apps.submitted_7d)}` : "", hint: "submitted last 7d", iconName: "kanban" })}
          ${statCard({ label: "Task backlog", value: num(taskBacklog), hint: `${num(taskFailures)} failed/dead`, iconName: "server", tone: taskFailures ? "warning" : "", href: "/admin/system" })}
          ${statCard({ label: "Runs (24h)", value: num((runs.succeeded || 0) + (runs.failed || 0)), hint: `${num(runs.succeeded || 0)} ok · ${num(runs.failed || 0)} failed`, iconName: "activity", tone: runs.failed ? "warning" : "success", href: "/admin/system" })}
        </div>

        <div class="split-wide mb-4">
          ${panel({
            code: "TREND",
            title: "Signups Trend",
            body: barChart(trendData, { height: 170, labels: ["New accounts"] }),
          })}

          ${panel({
            code: "TIERS",
            title: "Users by Plan",
            body: planBars.length
              ? hbars(planBars)
              : html`<p class="muted small">No plan distribution data available.</p>`,
          })}
        </div>

        <div class="split">
          ${panel({
            code: "RUNTIME",
            title: "System Status",
            body: keyValue([
              ["Version", html`<span class="mono">${sys.version || "—"}</span>`],
              ["Environment", badge(String(sys.environment || "unknown").toUpperCase(), sys.environment === "production" ? "accent" : "info")],
              ["Database", html`<span class="mono">${sys.database || "—"}</span>`],
              ["AI Engine", html`<span>${badge(ai.available ? "Available" : "Local fallback", ai.available ? "success" : "neutral")} <span class="tiny mono muted">${ai.provider || "local"}${ai.model ? ` · ${ai.model}` : ""}</span></span>`],
              ["Email Delivery", badge(sys.email_enabled ? "Configured" : "Disabled", sys.email_enabled ? "success" : "warning")],
              ["Storage", html`<span class="mono">${typeof sys.storage === "object" ? (sys.storage?.backend || JSON.stringify(sys.storage)) : (sys.storage || "—")}</span>`],
            ]),
          })}

          ${panel({
            code: "NAV",
            title: "Admin Consoles",
            body: html`<div class="stack-sm">
              <a class="admin-nav-card" href="/admin/users">${icon("users", { size: 18 })}<div><b class="small">Users</b><div class="tiny muted">Roles, plans, verification &amp; sessions</div></div></a>
              <a class="admin-nav-card" href="/admin/system">${icon("server", { size: 18 })}<div><b class="small">Workers &amp; Queue</b><div class="tiny muted">Retry tasks, runs &amp; maintenance</div></div></a>
              <a class="admin-nav-card" href="/admin/sources">${icon("database", { size: 18 })}<div><b class="small">Job Sources</b><div class="tiny muted">Connector error rates &amp; yield</div></div></a>
              <a class="admin-nav-card" href="/admin/activity">${icon("log", { size: 18 })}<div><b class="small">Global Audit Log</b><div class="tiny muted">Cross-tenant events &amp; errors</div></div></a>
              <a class="admin-nav-card" href="/admin/settings">${icon("settings", { size: 18 })}<div><b class="small">Platform Settings</b><div class="tiny muted">Registration, maintenance &amp; banners</div></div></a>
            </div>`,
          })}
        </div>
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.load(v),
    },
  };
}
