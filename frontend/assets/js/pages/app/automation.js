// Automation — autopilot controls, apply mode safety gate, cadence, caps & run history.
import { api } from "../../lib/api.js";
import { attr, cx, html } from "../../lib/dom.js";
import { timeAgo, titleCase } from "../../lib/format.js";
import { notifyError, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import { badge, errorState, hazard, loading, pageHeader, pagination, panel, statusBadge, toggle } from "../../components/widgets.js";
import { refreshCounts } from "../../main.js";
import { APPLY_MODES, callout, durationLabel, hourLabel, options, statChips, timeCell, validationText, withBusy } from "../_ops.js";

const HOURS = Array.from({ length: 24 }, (_, h) => ({ value: h, label: hourLabel(h) }));

export default function automationPage() {
  return {
    state: {
      loading: true,
      error: null,
      settings: null,
      limits: {},
      status: null,
      runs: { items: [], total: 0, page: 1, pages: 1 },
      runFilters: { kind: "", status: "", page: 1 },
      applyMode: "approval",
      ackAuto: false,
      saving: false,
      saveError: "",
      initialApplyMode: "approval",
    },

    init(view) {
      return this.load(view);
    },

    async load(view) {
      view.set({ loading: !view.state.settings, error: null });
      try {
        const rf = view.state.runFilters;
        const [settingsRes, status, runs] = await Promise.all([
          api.get("/automation/settings"),
          api.get("/automation/status"),
          api.get("/automation/runs", { kind: rf.kind || undefined, status: rf.status || undefined, page: rf.page || 1, page_size: 15 }),
        ]);
        const limits = settingsRes.plan_limits || {};
        const mode = settingsRes.apply_mode || "approval";
        view.set({
          loading: false,
          settings: settingsRes,
          limits,
          status,
          runs,
          applyMode: mode,
          initialApplyMode: mode,
          ackAuto: mode === "auto",
        });
      } catch (err) {
        view.set({ loading: false, error: err });
      }
    },

    async loadRuns(view) {
      const rf = view.state.runFilters;
      try {
        const runs = await api.get("/automation/runs", { kind: rf.kind || undefined, status: rf.status || undefined, page: rf.page || 1, page_size: 15 });
        view.set({ runs });
      } catch (err) {
        notifyError(err, "Could not load runs");
      }
    },

    renderHero(s) {
      const st = s.status || {};
      const stateKey = st.paused ? "paused" : st.discovery_enabled === false ? "off" : "active";
      const stateTitle = {
        active: "Autopilot running",
        paused: st.pause_until ? `Paused until ${new Date(st.pause_until).toLocaleString()}` : "Autopilot paused",
        off: "Discovery disabled",
      }[stateKey];
      const worker = st.worker || {};

      return html`<section class="${cx("auto-hero", `is-${stateKey}`)}">
        ${stateKey === "paused" ? hazard() : ""}
        <div class="auto-hero-body">
          <div class="auto-hero-state">
            <div class="auto-orb">${icon(stateKey === "active" ? "cpu" : stateKey === "paused" ? "pause" : "x", { size: 22 })}</div>
            <div>
              <div class="row mb-2">
                <span class="designation">AUTOPILOT STATUS</span>
                ${badge(worker.alive ? "Worker online" : "Worker offline", worker.alive ? "success" : "danger", { dot: true })}
              </div>
              <h2>${stateTitle}</h2>
              <div class="tiny mono muted">
                Apply mode: <b>${titleCase(st.apply_mode || s.applyMode)}</b>
                ${worker.last_heartbeat ? ` · Heartbeat ${timeAgo(worker.last_heartbeat)}` : ""}
              </div>
            </div>
          </div>

          <div class="auto-hero-actions">
            ${st.paused ? html`
              <button type="button" class="btn btn-success btn-sm" data-action="resume">${icon("play", { size: 14 })} Resume</button>
            ` : html`
              <button type="button" class="btn btn-secondary btn-sm" data-action="pause" data-hours="24">${icon("pause", { size: 14 })} Pause 24h</button>
              <button type="button" class="btn btn-ghost btn-sm" data-action="pause" data-hours="">Pause indefinitely</button>
            `}
            <div class="btn-group" role="group" aria-label="Trigger background run">
              <button type="button" class="btn btn-primary btn-sm" data-action="runNow" data-kind="discovery">${icon("radar", { size: 14 })} Discover</button>
              <button type="button" class="btn btn-secondary btn-sm" data-action="runNow" data-kind="matching">Match</button>
              <button type="button" class="btn btn-secondary btn-sm" data-action="runNow" data-kind="apply">Apply queue</button>
              <button type="button" class="btn btn-secondary btn-sm" data-action="runNow" data-kind="digest">Digest</button>
            </div>
          </div>
        </div>

        <div class="auto-hero-strip">
          <div class="auto-strip-cell">
            <div class="auto-strip-label">Submitted today</div>
            <div class="auto-strip-val">${st.applications_today ?? 0} / ${st.daily_cap ?? s.settings?.daily_application_cap ?? "—"}</div>
          </div>
          <div class="auto-strip-cell">
            <div class="auto-strip-label">Pending approval</div>
            <div class="auto-strip-val"><a class="link" href="/app/queue">${st.queue_pending ?? 0}</a></div>
          </div>
          <div class="auto-strip-cell">
            <div class="auto-strip-label">Tasks queued</div>
            <div class="auto-strip-val">${st.tasks_queued ?? 0}</div>
          </div>
          <div class="auto-strip-cell">
            <div class="auto-strip-label">Last discovery</div>
            <div class="auto-strip-val">${st.last_discovery_at ? timeAgo(st.last_discovery_at) : "Never"}</div>
          </div>
          <div class="auto-strip-cell">
            <div class="auto-strip-label">Next discovery</div>
            <div class="auto-strip-val">${st.next_discovery_at ? timeAgo(st.next_discovery_at) : "—"}</div>
          </div>
        </div>
      </section>`;
    },

    render(s) {
      if (s.loading) return loading("Loading automation settings");
      if (s.error) return errorState(s.error);
      const cfg = s.settings || {};
      const lim = s.limits || {};
      const minInterval = lim.min_discovery_interval_minutes ?? 15;
      const maxDailyCap = lim.applications_per_day ?? 100;
      const needsAck = s.applyMode === "auto" && s.initialApplyMode !== "auto";

      return html`<div>
        ${pageHeader({
          code: "SYS-02 · AUTOPILOT",
          title: "Automation",
          description: "Control discovery cadence, AI matching, application safety modes, daily submission caps, quiet hours, and digests.",
          actions: html`<button type="button" class="btn btn-secondary" data-action="reload">${icon("refresh", { size: 15 })} Refresh</button>`,
        })}

        ${this.renderHero(s)}

        <form data-submit="save" class="stack-lg" novalidate>
          <!-- Discovery & Matching -->
          ${panel({
            code: "CFG-01",
            title: "Discovery & Matching",
            body: html`<div class="stack">
              <div>
                ${toggle({ label: "Enable scheduled job discovery", name: "discovery_enabled", checked: !!cfg.discovery_enabled, help: "Periodically poll all enabled connectors and deduplicate new postings." })}
                ${toggle({ label: "Enable automatic matching", name: "matching_enabled", checked: !!cfg.matching_enabled, help: "Score every newly discovered role against your profile and preferences." })}
                ${toggle({ label: "Use AI-assisted matching", name: "use_ai_matching", checked: !!cfg.use_ai_matching, help: "Uses configured LLM when available; falls back to deterministic local scoring." })}
              </div>
              <div class="form-grid">
                <label class="field">
                  <span class="field-label">Discovery interval (minutes)</span>
                  <input type="number" name="discovery_interval_minutes" data-type="number" min="${minInterval}" max="10080" value="${cfg.discovery_interval_minutes ?? 120}" />
                  <span class="field-help">Minimum for your plan: <b>${minInterval} min</b>.</span>
                </label>
                <label class="field">
                  <span class="field-label">Notify match score threshold</span>
                  <input type="number" name="notify_min_match_score" data-type="number" min="0" max="100" value="${cfg.notify_min_match_score ?? 80}" />
                  <span class="field-help">Send job-match alerts at or above this score (0–100).</span>
                </label>
              </div>
            </div>`,
          })}

          <!-- Apply Mode -->
          ${panel({
            code: "CFG-02 · SAFETY GATE",
            title: "Application Mode",
            body: html`<div class="stack">
              <div class="mode-grid" role="radiogroup" aria-label="Apply mode">
                ${Object.entries(APPLY_MODES).map(([key, meta]) => html`<button type="button" role="radio" aria-checked="${s.applyMode === key}"
                  class="${cx("mode-card", key === "auto" && "mode-auto", s.applyMode === key && "active")}"
                  data-action="selectMode" data-value="${key}">
                  <div class="mode-card-head">
                    ${icon(meta.icon, { size: 15 })}
                    <span>${meta.label}</span>
                  </div>
                  <p>${meta.help}</p>
                </button>`)}
              </div>

              ${s.applyMode === "auto" ? html`<div class="ack-box">
                ${hazard()}
                <div class="row">
                  ${icon("alert", { size: 18 })}
                  <strong>Auto-apply safety notice</strong>
                </div>
                <p class="small text-2 mt-0">Auto mode submits ONLY through your own configured <b>email_smtp</b> or <b>webhook_submit</b> channel when verification has <b>zero issues</b>, score meets your threshold, and daily cap allows. It never scrapes or auto-submits on LinkedIn, Indeed, or Wellfound.</p>
                <label class="check-row">
                  <input type="checkbox" name="acknowledge_auto_apply" data-change="toggleAck" ${attr("checked", s.ackAuto)} />
                  <span><b>I understand and acknowledge</b> that verified, high-scoring applications may be sent automatically via my configured channels.</span>
                </label>
                ${needsAck && !s.ackAuto ? html`<p class="tiny danger mt-0">Check this acknowledgment before saving auto mode.</p>` : ""}
              </div>` : ""}

              <div class="form-grid-3">
                <label class="field">
                  <span class="field-label">Auto-queue min score</span>
                  <input type="number" name="auto_queue_min_score" data-type="number" min="0" max="100" value="${cfg.auto_queue_min_score ?? 75}" />
                  <span class="field-help">Jobs at or above this score are prepared into the queue.</span>
                </label>
                <label class="field">
                  <span class="field-label">Auto-apply min score</span>
                  <input type="number" name="auto_apply_min_score" data-type="number" min="0" max="100" value="${cfg.auto_apply_min_score ?? 88}" />
                  <span class="field-help">Minimum score required for automatic submission.</span>
                </label>
                <label class="field">
                  <span class="field-label">Daily application cap</span>
                  <input type="number" name="daily_application_cap" data-type="number" min="0" max="${maxDailyCap}" value="${cfg.daily_application_cap ?? 10}" />
                  <span class="field-help">Plan limit: <b>${maxDailyCap} / day</b>.</span>
                </label>
              </div>
            </div>`,
          })}

          <!-- Cover Letters & Quiet Hours & Notifications -->
          <div class="grid-2">
            ${panel({
              code: "CFG-03",
              title: "Cover Letters & Quiet Hours",
              body: html`<div class="stack">
                <div>
                  ${toggle({ label: "Auto-generate cover letters", name: "auto_generate_cover_letters", checked: !!cfg.auto_generate_cover_letters, help: "Draft a tailored cover letter when preparing applications." })}
                  ${toggle({ label: "Require cover letter review", name: "require_cover_letter_review", checked: !!cfg.require_cover_letter_review, help: "Block approval until drafted cover letters are explicitly approved." })}
                </div>
                <div class="form-grid">
                  <label class="field">
                    <span class="field-label">Quiet hours start</span>
                    <select name="quiet_hours_start" data-type="nullable">
                      <option value="">Off</option>
                      ${HOURS.map((h) => html`<option value="${h.value}" ${attr("selected", cfg.quiet_hours_start !== null && cfg.quiet_hours_start !== undefined && String(cfg.quiet_hours_start) === String(h.value))}>${h.label}</option>`)}
                    </select>
                  </label>
                  <label class="field">
                    <span class="field-label">Quiet hours end</span>
                    <select name="quiet_hours_end" data-type="nullable">
                      <option value="">Off</option>
                      ${HOURS.map((h) => html`<option value="${h.value}" ${attr("selected", cfg.quiet_hours_end !== null && cfg.quiet_hours_end !== undefined && String(cfg.quiet_hours_end) === String(h.value))}>${h.label}</option>`)}
                    </select>
                  </label>
                </div>
              </div>`,
            })}

            ${panel({
              code: "CFG-04",
              title: "Notifications & Daily Digest",
              body: html`<div class="stack">
                <div>
                  ${toggle({ label: "In-app notifications", name: "notify_in_app", checked: !!cfg.notify_in_app })}
                  ${toggle({ label: "Email notifications", name: "notify_email", checked: !!cfg.notify_email })}
                  ${toggle({ label: "Daily digest summary", name: "daily_digest", checked: !!cfg.daily_digest, help: "Receive a daily roundup of new matches and pipeline changes." })}
                </div>
                <div class="form-grid">
                  <label class="field">
                    <span class="field-label">Daily digest hour</span>
                    <select name="digest_hour" data-type="number">
                      ${HOURS.map((h) => html`<option value="${h.value}" ${attr("selected", Number(cfg.digest_hour ?? 8) === h.value)}>${h.label}</option>`)}
                    </select>
                  </label>
                  <label class="field">
                    <span class="field-label">Notification webhook URL</span>
                    <input type="url" name="notify_webhook_url" value="${cfg.notify_webhook_url || ""}" placeholder="https://hooks.example.com/..." />
                  </label>
                </div>
              </div>`,
            })}
          </div>

          ${s.saveError ? callout("danger", "alert", s.saveError) : ""}

          <div class="row-end">
            <button type="submit" class="${cx("btn btn-primary btn-lg", s.saving && "loading")}">${icon("check", { size: 16 })} Save automation settings</button>
          </div>
        </form>

        <!-- Recent Runs -->
        <div class="mt-6">
          ${panel({
            code: "RUN-05 · TELEMETRY",
            title: "Recent Automation Runs",
            flush: true,
            actions: html`
              <select aria-label="Filter runs by kind" data-change="runFilter" name="kind" style="width:auto;min-width:130px">
                <option value="">All kinds</option>
                ${options(["discovery", "matching", "apply", "digest", "reminders", "import"], s.runFilters.kind, titleCase)}
              </select>
              <select aria-label="Filter runs by status" data-change="runFilter" name="status" style="width:auto;min-width:130px">
                <option value="">All statuses</option>
                ${options(["running", "succeeded", "partial", "failed"], s.runFilters.status, titleCase)}
              </select>
              <button type="button" class="icon-btn sm" data-action="reloadRuns" title="Refresh runs" aria-label="Refresh runs">${icon("refresh", { size: 15 })}</button>
            `,
            body: html`<div>
              <div class="table-wrap">
                <table class="table">
                  <thead>
                    <tr>
                      <th>Kind</th>
                      <th>Trigger</th>
                      <th>Status</th>
                      <th>Started</th>
                      <th>Duration</th>
                      <th>Stats</th>
                      <th>Error</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    ${(s.runs.items || []).length === 0
                      ? html`<tr><td colspan="8" class="muted" style="text-align:center;padding:28px">No automation runs recorded yet.</td></tr>`
                      : s.runs.items.map((r) => html`<tr data-key="run-${r.id}">
                        <td><b class="mono small">${titleCase(r.kind)}</b></td>
                        <td class="tiny mono muted">${titleCase(r.trigger || "schedule")}</td>
                        <td>${statusBadge(r.status)}</td>
                        <td>${timeCell(r.started_at)}</td>
                        <td class="mono small">${durationLabel(r.duration_ms)}</td>
                        <td>${statChips(r.stats)}</td>
                        <td class="tiny danger">${r.error ? html`<span class="clamp-2">${r.error}</span>` : html`<span class="faint">—</span>`}</td>
                        <td><a class="ops-fix" href="/app/activity?run_id=${encodeURIComponent(r.id)}">Logs ${icon("arrowRight", { size: 11 })}</a></td>
                      </tr>`)}
                  </tbody>
                </table>
              </div>
              <div class="panel-body">${pagination(s.runs, "runPage")}</div>
            </div>`,
          })}
        </div>
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.load(v),
      reloadRuns: (e, el, v) => v.loadRuns(v),
      selectMode(e, el, v) {
        const mode = el.dataset.value;
        v.set({ applyMode: mode, saveError: "" });
      },
      toggleAck(e, el, v) { v.set({ ackAuto: el.checked, saveError: "" }); },
      async save(e, form, data, v) {
        if (v.state.applyMode === "auto" && v.state.initialApplyMode !== "auto" && !v.state.ackAuto) {
          return v.set({ saveError: "Please acknowledge the auto-apply safety notice before enabling Auto mode." });
        }
        const payload = {
          discovery_enabled: !!data.discovery_enabled,
          matching_enabled: !!data.matching_enabled,
          use_ai_matching: !!data.use_ai_matching,
          discovery_interval_minutes: data.discovery_interval_minutes,
          notify_min_match_score: data.notify_min_match_score,
          apply_mode: v.state.applyMode,
          auto_queue_min_score: data.auto_queue_min_score,
          auto_apply_min_score: data.auto_apply_min_score,
          daily_application_cap: data.daily_application_cap,
          auto_generate_cover_letters: !!data.auto_generate_cover_letters,
          require_cover_letter_review: !!data.require_cover_letter_review,
          quiet_hours_start: data.quiet_hours_start === "" || data.quiet_hours_start === null ? null : Number(data.quiet_hours_start),
          quiet_hours_end: data.quiet_hours_end === "" || data.quiet_hours_end === null ? null : Number(data.quiet_hours_end),
          notify_in_app: !!data.notify_in_app,
          notify_email: !!data.notify_email,
          notify_webhook_url: data.notify_webhook_url?.trim() || "",
          daily_digest: !!data.daily_digest,
          digest_hour: data.digest_hour ?? 8,
        };
        if (v.state.applyMode === "auto" && v.state.ackAuto) payload.acknowledge_auto_apply = true;

        v.set({ saving: true, saveError: "" });
        try {
          const updated = await api.put("/automation/settings", payload);
          toast("Automation settings saved", "success");
          v.set({
            saving: false,
            settings: { ...v.state.settings, ...updated },
            initialApplyMode: updated.apply_mode || v.state.applyMode,
          });
          await v.load(v);
          refreshCounts();
        } catch (err) {
          v.set({ saving: false, saveError: validationText(err) });
        }
      },
      async pause(e, el, v) {
        const hrs = el.dataset.hours;
        await withBusy(el, async () => {
          try {
            const status = await api.post("/automation/pause", { hours: hrs ? Number(hrs) : null });
            toast(hrs ? `Autopilot paused for ${hrs} hours` : "Autopilot paused indefinitely", "warning");
            v.set({ status });
            refreshCounts();
          } catch (err) {
            notifyError(err, "Could not pause autopilot");
          }
        });
      },
      async resume(e, el, v) {
        await withBusy(el, async () => {
          try {
            const status = await api.post("/automation/resume");
            toast("Autopilot resumed", "success");
            v.set({ status });
            refreshCounts();
          } catch (err) {
            notifyError(err, "Could not resume autopilot");
          }
        });
      },
      async runNow(e, el, v) {
        const kind = el.dataset.kind;
        await withBusy(el, async () => {
          try {
            await api.post("/automation/run", { kind });
            toast(`${titleCase(kind)} run queued`, "success");
            await v.loadRuns(v);
            refreshCounts();
          } catch (err) {
            notifyError(err, `Could not start ${kind}`);
          }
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
    },
  };
}
