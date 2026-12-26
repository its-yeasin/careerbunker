// Admin Job Sources — platform-wide source connector health & ingestion yield table.
import { api } from "../../lib/api.js";
import { cx, html } from "../../lib/dom.js";
import { num, titleCase } from "../../lib/format.js";
import { icon } from "../../components/icons.js";
import { badge, emptyState, errorState, loading, pageHeader, progressBar, statCard } from "../../components/widgets.js";
import { options, timeCell } from "../_ops.js";

export default function adminSourcesPage() {
  return {
    state: {
      loading: true,
      error: null,
      items: [],
      q: "",
      kind: "",
      onlyErrors: false,
    },

    init(view) {
      return this.load(view);
    },

    async load(view) {
      view.set({ loading: !view.state.items.length, error: null });
      try {
        const res = await api.get("/admin/sources");
        view.set({ loading: false, items: res?.items || [] });
      } catch (err) {
        view.set({ loading: false, error: err });
      }
    },

    render(s) {
      const items = s.items || [];
      const kinds = Array.from(new Set(items.map((x) => x.kind).filter(Boolean))).sort();
      const totalEnabled = items.reduce((a, x) => a + (x.enabled_connections || 0), 0);
      const totalErrors = items.reduce((a, x) => a + (x.errors || 0), 0);
      const jobs7d = items.reduce((a, x) => a + (x.jobs_7d || 0), 0);

      const q = s.q.trim().toLowerCase();
      const filtered = items.filter((it) => {
        if (s.kind && it.kind !== s.kind) return false;
        if (s.onlyErrors && !(it.errors > 0)) return false;
        if (q && !`${it.name} ${it.key} ${it.kind}`.toLowerCase().includes(q)) return false;
        return true;
      });

      return html`<div>
        ${pageHeader({
          code: "ADM-04 · CONNECTORS",
          title: "Job Sources",
          description: "Global health matrix across all job boards, ATS APIs, feeds, inbox connectors, and assisted platforms.",
          actions: html`<button type="button" class="btn btn-secondary" data-action="reload">${icon("refresh", { size: 15 })} Refresh</button>`,
        })}

        <div class="stats">
          ${statCard({ label: "Registered sources", value: num(items.length), iconName: "database" })}
          ${statCard({ label: "Enabled connections", value: num(totalEnabled), iconName: "plug", tone: totalEnabled ? "success" : "" })}
          ${statCard({ label: "Active errors", value: num(totalErrors), iconName: "alert", tone: totalErrors ? "warning" : "success" })}
          ${statCard({ label: "Jobs ingested (7d)", value: num(jobs7d), iconName: "radar" })}
        </div>

        <div class="filters">
          <div class="search-input">
            ${icon("search", { size: 15 })}
            <input name="q" value="${s.q}" placeholder="Filter sources…" aria-label="Filter sources" data-input="search" data-debounce="120" />
          </div>
          <select name="kind" aria-label="Filter by source kind" data-change="kindChange">
            <option value="">All kinds</option>
            ${options(kinds, s.kind, titleCase)}
          </select>
          <label class="check-pill">
            <input type="checkbox" data-change="toggleErrors" ${s.onlyErrors ? "checked" : ""} />
            <span>Errors only</span>
          </label>
        </div>

        ${s.loading ? loading("Loading source health") : s.error ? errorState(s.error) : filtered.length === 0 ? emptyState({
          iconName: "database",
          title: "No sources match this filter",
        }) : html`<div class="panel panel-flush">
          <div class="table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th>Source</th>
                  <th>Kind</th>
                  <th class="num">Enabled / Total</th>
                  <th>Health</th>
                  <th class="num">Errors</th>
                  <th class="num">Jobs (total)</th>
                  <th class="num">Jobs (7d)</th>
                  <th>Last success</th>
                </tr>
              </thead>
              <tbody>
                ${filtered.map((src) => {
                  const total = src.connections || 0;
                  const errs = src.errors || 0;
                  const healthPct = total === 0 ? 100 : Math.max(0, Math.round(((total - errs) / total) * 100));
                  const tone = errs === 0 ? "success" : healthPct >= 70 ? "warning" : "danger";
                  return html`<tr data-key="asrc-${src.key}">
                    <td>
                      <div class="list-item-title">${src.name}</div>
                      <div class="tiny mono muted">${src.key}</div>
                    </td>
                    <td>${badge(titleCase(src.kind || "other"), "outline")}</td>
                    <td class="num">${num(src.enabled_connections || 0)} / ${num(total)}</td>
                    <td style="min-width:120px">
                      ${total === 0 ? html`<span class="tiny faint mono">No links</span>` : html`<div class="row">
                        <div class="grow">${progressBar(healthPct, { tone, label: `${healthPct}% healthy` })}</div>
                        <span class="tiny mono muted">${healthPct}%</span>
                      </div>`}
                    </td>
                    <td class="num">${errs > 0 ? badge(num(errs), "danger") : html`<span class="faint">0</span>`}</td>
                    <td class="num">${num(src.jobs_total || 0)}</td>
                    <td class="num">${num(src.jobs_7d || 0)}</td>
                    <td>${timeCell(src.last_success_at)}</td>
                  </tr>`;
                })}
              </tbody>
            </table>
          </div>
        </div>`}
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.load(v),
      search: (e, el, v) => v.set({ q: el.value }),
      kindChange: (e, el, v) => v.set({ kind: el.value }),
      toggleErrors: (e, el, v) => v.set({ onlyErrors: el.checked }),
    },
  };
}
