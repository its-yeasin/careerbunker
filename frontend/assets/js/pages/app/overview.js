// Dashboard Overview (/app).
import { api } from "../../lib/api.js";
import { cx, html } from "../../lib/dom.js";
import { fmtDateTime, num, pct, statusLabel, timeAgo, titleCase } from "../../lib/format.js";
import { notifyError, toast } from "../../lib/ui.js";
import { refreshCounts } from "../../main.js";
import { icon } from "../../components/icons.js";
import {
  barChart, companyLogo, emptyState, errorState, hbars, loading,
  pageHeader, panel, progressBar, scoreGauge, statCard, statusBadge,
} from "../../components/widgets.js";
import { firstName, withBusy } from "../_kit.js";

function shortDate(iso) {
  if (!iso) return "";
  return String(iso).slice(5, 10);
}

export default function overview({ user }) {
  return {
    state: { data: null, loading: true, error: null },
    async init(view) {
      await view.actions.load(view);
    },
    render(s) {
      if (s.loading) return loading("Loading command overview");
      if (s.error) return errorState(s.error, "reload");
      const d = s.data || {};
      const st = d.stats || {};
      const auto = d.automation || {};
      const checklist = d.setup_checklist || [];
      const doneCount = checklist.filter((c) => c.done).length;
      const trend = (d.discovery_trend || []).map((t) => ({ label: shortDate(t.date), value: t.count || 0 }));
      const pipeline = (d.pipeline || []).map((p) => ({
        label: p.label || statusLabel(p.status),
        value: p.count || 0,
        tone: { offer: "success", accepted: "success", interviewing: "info", submitted: "accent", rejected: "danger", withdrawn: "neutral" }[p.status] || "",
      }));
      const matches = d.top_matches || [];
      const interviews = d.upcoming_interviews || [];
      const activity = d.recent_activity || [];
      const paused = !!auto.paused;
      const greet = firstName(user);

      return html`
        ${pageHeader({
          code: "CMD-01 · OVERVIEW",
          title: greet ? `Command Center, ${greet}` : "Command Center",
          description: "Live status of job discovery, dossier readiness, approval queue, and active applications.",
          actions: html`
            <button type="button" class="btn btn-secondary btn-sm" data-action="reload">${icon("refresh", { size: 15 })} Refresh</button>
            <a class="btn btn-primary btn-sm" href="/app/discovery">${icon("radar", { size: 15 })} Discover jobs</a>
          `,
        })}

        <div class="stats">
          ${statCard({ label: "Jobs discovered", value: num(st.jobs_discovered ?? 0), delta: st.new_today ? `+${st.new_today}` : "", hint: "today", iconName: "radar", href: "/app/discovery" })}
          ${statCard({ label: "Recommended", value: num(st.recommended ?? 0), hint: "above threshold", iconName: "target", tone: "accent", href: "/app/recommended" })}
          ${statCard({ label: "Pending approval", value: num(st.pending_approval ?? 0), hint: "in queue", iconName: "queue", tone: st.pending_approval ? "warning" : "", href: "/app/queue" })}
          ${statCard({ label: "Applications (30d)", value: num(st.submitted_30d ?? 0), hint: `${num(st.applications_total ?? 0)} total`, iconName: "kanban", href: "/app/tracker" })}
          ${statCard({ label: "Interviews", value: num(st.interviews_upcoming ?? 0), hint: `${num(st.offers ?? 0)} offers`, iconName: "handshake", tone: st.offers ? "success" : "", href: "/app/interviews" })}
          ${statCard({ label: "Response rate", value: pct(st.response_rate ?? 0), hint: `${num(st.saved ?? 0)} saved`, iconName: "activity", href: "/app/tracker" })}
        </div>

        <div class="split">
          <div class="stack">
            ${panel({
              code: "TELEMETRY · 14D",
              title: "Discovery trend",
              actions: html`<a class="btn btn-ghost btn-xs" href="/app/discovery">View feed ${icon("arrowRight", { size: 13 })}</a>`,
              body: barChart(trend, { height: 165, keys: ["value"], labels: ["Discovered jobs"] }),
            })}

            ${panel({
              code: "PIPELINE",
              title: "Application funnel",
              actions: html`<a class="btn btn-ghost btn-xs" href="/app/tracker">Open tracker ${icon("arrowRight", { size: 13 })}</a>`,
              body: pipeline.length ? hbars(pipeline) : emptyState({ iconName: "kanban", title: "No applications yet", message: "Queue a matched job to populate your pipeline." }),
            })}

            ${panel({
              code: "RADAR · TOP 5",
              title: "Highest-scoring matches",
              flush: true,
              actions: html`<a class="btn btn-ghost btn-xs" href="/app/recommended">See all ${icon("arrowRight", { size: 13 })}</a>`,
              body: matches.length
                ? html`<div class="list">${matches.map((uj) => {
                  const j = uj.job || {};
                  return html`<a class="ov-match-row" href="/app/jobs/${uj.id}">
                    ${companyLogo(j.company, j.company_logo, 38)}
                    <div class="grow" style="min-width:0">
                      <div class="list-item-title truncate">${j.title || "Untitled role"}</div>
                      <div class="list-item-sub truncate">${j.company || "Unknown company"}${j.location ? ` · ${j.location}` : ""}${j.remote_type && j.remote_type !== "unknown" ? ` · ${titleCase(j.remote_type)}` : ""}</div>
                    </div>
                    <div class="row" style="gap:10px">
                      ${scoreGauge(uj.match_score, { size: "sm" })}
                      ${statusBadge(uj.status)}
                    </div>
                  </a>`;
                })}</div>`
                : emptyState({
                  iconName: "target",
                  title: "No matches scored yet",
                  message: "Connect job sources or run discovery to start ranking opportunities.",
                  action: html`<a class="btn btn-primary btn-sm" href="/app/connections">Connect sources</a>`,
                }),
            })}

            ${panel({
              code: "LOG · RECENT",
              title: "Recent activity",
              flush: true,
              actions: html`<a class="btn btn-ghost btn-xs" href="/app/activity">Full log ${icon("arrowRight", { size: 13 })}</a>`,
              body: activity.length
                ? html`<div class="list">${activity.map((ev) => html`<div class="list-item">
                    <span class="${cx("badge", ev.level === "error" ? "badge-danger" : ev.level === "warning" ? "badge-warning" : "badge-neutral")}">${titleCase(ev.category)}</span>
                    <div class="grow" style="min-width:0">
                      <div class="small truncate">${ev.message || ev.action}</div>
                    </div>
                    <span class="tiny mono muted nowrap">${timeAgo(ev.created_at)}</span>
                  </div>`)}</div>`
                : emptyState({ iconName: "log", title: "No activity recorded yet" }),
            })}
          </div>

          <div class="stack">
            ${panel({
              code: "AUTOPILOT",
              title: "Automation status",
              actions: html`<span class="${cx("badge", paused ? "badge-warning" : auto.discovery_enabled ? "badge-success" : "badge-danger")}" ><i class="dot"></i>${paused ? "Paused" : auto.discovery_enabled ? "Active" : "Disabled"}</span>`,
              body: html`<div class="stack">
                <div class="ov-auto-grid">
                  <div class="ov-auto-kv"><span>Apply mode</span><b>${titleCase(auto.apply_mode || "approval")}</b></div>
                  <div class="ov-auto-kv"><span>Daily cap</span><b>${auto.applications_today ?? 0} / ${auto.daily_cap ?? 0}</b></div>
                  <div class="ov-auto-kv"><span>Tasks queued</span><b>${auto.tasks_queued ?? 0}</b></div>
                  <div class="ov-auto-kv"><span>Worker</span><b class="${auto.worker?.alive ? "success" : "warning"}">${auto.worker?.alive ? "Online" : "Idle / Unknown"}</b></div>
                </div>
                <div class="small muted">
                  <div>Last scan: <span class="mono">${auto.last_discovery_at ? timeAgo(auto.last_discovery_at) : "Never"}</span></div>
                  <div>Next scan: <span class="mono">${auto.next_discovery_at ? fmtDateTime(auto.next_discovery_at) : "Not scheduled"}</span></div>
                </div>
                <div class="row" style="flex-wrap:wrap">
                  <button type="button" class="btn btn-primary btn-sm grow" data-action="runNow" data-kind="discovery">${icon("play", { size: 14 })} Run discovery</button>
                  <button type="button" class="btn btn-secondary btn-sm" data-action="togglePause">${icon(paused ? "play" : "pause", { size: 14 })} ${paused ? "Resume" : "Pause 24h"}</button>
                </div>
                <a class="btn btn-ghost btn-sm btn-block" href="/app/automation">Configure automation ${icon("arrowRight", { size: 14 })}</a>
              </div>`,
            })}

            ${panel({
              code: "INTERVIEWS",
              title: "Upcoming schedule",
              flush: true,
              actions: html`<a class="btn btn-ghost btn-xs" href="/app/interviews">Manage ${icon("arrowRight", { size: 13 })}</a>`,
              body: interviews.length
                ? html`<div class="list">${interviews.map((iv) => html`<a class="list-item" href="/app/interviews">
                    ${icon("calendar", { size: 16, cls: "accent" })}
                    <div class="grow" style="min-width:0">
                      <div class="list-item-title truncate">${iv.round_name || "Interview"} · ${iv.application?.company || ""}</div>
                      <div class="list-item-sub truncate">${iv.application?.role_title || ""} · ${fmtDateTime(iv.scheduled_at)}</div>
                    </div>
                  </a>`)}</div>`
                : emptyState({ iconName: "calendar", title: "No upcoming interviews", message: "Scheduled rounds will appear here." }),
            })}

            ${checklist.length ? panel({
              code: "READINESS",
              title: "Setup checklist",
              actions: html`<span class="tiny mono muted">${doneCount}/${checklist.length}</span>`,
              body: html`
                <div class="ov-checklist-meta">
                  <span>Profile completeness: ${d.profile_completeness?.score ?? 0}%</span>
                  <span>${Math.round((doneCount / checklist.length) * 100)}% ready</span>
                </div>
                ${progressBar((doneCount / checklist.length) * 100, { tone: doneCount === checklist.length ? "success" : "" })}
                <div class="checklist mt-2">
                  ${checklist.map((it) => html`<a class="${cx("checklist-item", it.done && "done")}" href="${it.link}">
                    <span class="check-box">${icon("check", { size: 12 })}</span>
                    <span class="checklist-label grow">${it.label}</span>
                    ${icon("chevronRight", { size: 14, cls: "faint" })}
                  </a>`)}
                </div>
              `,
            }) : ""}
          </div>
        </div>
      `;
    },
    actions: {
      async load(view) {
        view.set({ loading: !view.state.data, error: null });
        try {
          const data = await api.get("/dashboard/overview");
          view.set({ data, loading: false, error: null });
        } catch (err) {
          view.set({ loading: false, error: err });
        }
      },
      reload(e, el, view) {
        view.actions.load(view);
      },
      async runNow(e, el, view) {
        await withBusy(el, async () => {
          try {
            await api.post("/automation/run", { kind: el.dataset.kind || "discovery" });
            toast("Discovery scan queued.", "success");
            refreshCounts();
            view.actions.load(view);
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async togglePause(e, el, view) {
        const paused = !!view.state.data?.automation?.paused;
        await withBusy(el, async () => {
          try {
            const status = paused ? await api.post("/automation/resume") : await api.post("/automation/pause", { hours: 24 });
            view.set({ data: { ...view.state.data, automation: status } });
            toast(paused ? "Automation resumed." : "Automation paused for 24 hours.", "success");
            refreshCounts();
          } catch (err) {
            notifyError(err);
          }
        });
      },
    },
  };
}
