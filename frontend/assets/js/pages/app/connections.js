// Platform Connections — catalog of job sources, assisted platforms & submission channels.
import { api } from "../../lib/api.js";
import { attr, cx, html } from "../../lib/dom.js";
import { timeAgo, titleCase } from "../../lib/format.js";
import { confirmDialog, notifyError, openDrawer, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import { badge, emptyState, errorState, loading, pageHeader, statCard, statusBadge } from "../../components/widgets.js";
import { callout, timeCell, validationText, withBusy } from "../_ops.js";

const GROUP_DEFS = [
  { key: "api_feed", code: "SRC-01", title: "APIs & Feeds", desc: "Public remote job APIs and RSS/JSON feeds synced on your discovery schedule." },
  { key: "ats", code: "SRC-02", title: "ATS Boards", desc: "Direct public API connectors for Greenhouse, Lever, Ashby, SmartRecruiters, and Workable boards." },
  { key: "crawler", code: "SRC-03", title: "Career Pages", desc: "Monitor specific company career pages using structured JobPosting metadata." },
  { key: "inbox", code: "SRC-04", title: "Inbox Alerts", desc: "Ingest official job-alert emails from your own IMAP mailbox — zero scraping." },
  { key: "assisted", code: "SRC-05", title: "Assisted Platforms", desc: "Compliant workflows for LinkedIn, Indeed, and Wellfound via alert emails or pasted links." },
  { key: "submission", code: "SRC-06", title: "Submission Channels", desc: "Your own delivery channels for approved or auto-apply submissions (SMTP email, webhook, or manual handoff)." },
  { key: "other", code: "SRC-07", title: "Other Integrations", desc: "Additional registered connectors." },
];

const KIND_ICONS = {
  api: "globe",
  feed: "rss",
  ats: "layers",
  crawler: "radar",
  inbox: "inbox",
  assisted: "handshake",
  manual: "user",
  submission: "send",
};

function groupKeyFor(source) {
  const k = source.key;
  const kind = source.kind;
  if (k === "email_smtp" || k === "webhook_submit" || kind === "submission" || kind === "channel" || kind === "delivery" || kind === "manual") {
    return "submission";
  }
  if (kind === "api" || kind === "feed") return "api_feed";
  if (kind === "ats") return "ats";
  if (kind === "crawler") return "crawler";
  if (kind === "inbox") return "inbox";
  if (kind === "assisted") return "assisted";
  return "other";
}

function sourceIcon(source) {
  if (source.key === "email_smtp") return "mail";
  if (source.key === "webhook_submit") return "link";
  if (source.key === "email_alerts") return "inbox";
  return KIND_ICONS[source.kind] || "plug";
}

function isSecretField(f) {
  return !!(f.secret || f.type === "password");
}

function renderSchemaField(field, conn, revealedSecrets) {
  const key = field.key;
  const secret = isSecretField(field);
  const savedSet = Array.isArray(conn?.secrets_set) && conn.secrets_set.includes(key);
  const configVal = conn?.config?.[key];
  const revealed = revealedSecrets.has(key);
  const reqMark = field.required ? html`<i class="req">*</i>` : "";

  if (secret) {
    return html`<div class="field" data-key="cf-${key}">
      <div class="row-between">
        <label class="field-label" for="conn-${key}">${field.label || titleCase(key)}${reqMark}</label>
        <span class="${cx("conn-secret-state", savedSet ? "set" : "unset")}">
          ${icon(savedSet ? "lock" : "key", { size: 11 })} ${savedSet ? "Saved · Encrypted" : "Not set"}
        </span>
      </div>
      <div class="input-group">
        <input id="conn-${key}" type="${revealed ? "text" : "password"}" name="secrets.${key}" autocomplete="new-password"
          value=""
          placeholder="${savedSet ? "Leave blank to keep saved secret" : (field.placeholder || "Enter secret value")}" />
        <button type="button" class="btn btn-secondary btn-sm" data-action="toggleSecret" data-key-name="${key}" aria-label="${revealed ? "Hide" : "Reveal"} ${field.label || key}">
          ${icon(revealed ? "eyeOff" : "eye", { size: 14 })}
        </button>
      </div>
      ${field.help ? html`<span class="field-help">${field.help}</span>` : savedSet ? html`<span class="field-help">Stored encrypted on the server. Values are never sent back to the browser.</span>` : ""}
    </div>`;
  }

  if (field.type === "bool") {
    return html`<label class="toggle-row" data-key="cf-${key}">
      <span class="toggle-text">
        <span class="toggle-label">${field.label || titleCase(key)}</span>
        ${field.help ? html`<span class="field-help">${field.help}</span>` : ""}
      </span>
      <span class="switch"><input type="checkbox" name="config.${key}" ${attr("checked", !!configVal)} /><i></i></span>
    </label>`;
  }

  if (field.type === "select") {
    const opts = (field.options || []).map((o) => (typeof o === "object" ? o : { value: o, label: titleCase(o) }));
    return html`<label class="field" data-key="cf-${key}">
      <span class="field-label">${field.label || titleCase(key)}${reqMark}</span>
      <select name="config.${key}">
        ${!field.required ? html`<option value="">Default</option>` : ""}
        ${opts.map((o) => html`<option value="${o.value}" ${attr("selected", String(o.value) === String(configVal ?? ""))}>${o.label}</option>`)}
      </select>
      ${field.help ? html`<span class="field-help">${field.help}</span>` : ""}
    </label>`;
  }

  if (field.type === "list") {
    const str = Array.isArray(configVal) ? configVal.join("\n") : (configVal || "");
    return html`<label class="field" data-key="cf-${key}">
      <span class="field-label">${field.label || titleCase(key)}${reqMark}</span>
      <textarea name="config.${key}" data-type="list" rows="3" placeholder="${field.placeholder || "One entry per line or comma-separated"}">${str}</textarea>
      ${field.help ? html`<span class="field-help">${field.help}</span>` : html`<span class="field-help">Separate items with commas or new lines.</span>`}
    </label>`;
  }

  if (field.type === "textarea") {
    return html`<label class="field" data-key="cf-${key}">
      <span class="field-label">${field.label || titleCase(key)}${reqMark}</span>
      <textarea name="config.${key}" rows="4" placeholder="${field.placeholder || ""}">${configVal ?? ""}</textarea>
      ${field.help ? html`<span class="field-help">${field.help}</span>` : ""}
    </label>`;
  }

  if (field.type === "number") {
    return html`<label class="field" data-key="cf-${key}">
      <span class="field-label">${field.label || titleCase(key)}${reqMark}</span>
      <input type="number" name="config.${key}" data-type="number" value="${configVal ?? ""}" placeholder="${field.placeholder || ""}" ${attr("required", !!field.required)} />
      ${field.help ? html`<span class="field-help">${field.help}</span>` : ""}
    </label>`;
  }

  return html`<label class="field" data-key="cf-${key}">
    <span class="field-label">${field.label || titleCase(key)}${reqMark}</span>
    <input type="text" name="config.${key}" value="${configVal ?? ""}" placeholder="${field.placeholder || ""}" ${attr("required", !!field.required)} />
    ${field.help ? html`<span class="field-help">${field.help}</span>` : ""}
  </label>`;
}

function openConfigureDrawer(source, existingConn) {
  const schema = Array.isArray(source.config_schema) ? source.config_schema : [];
  const configured = !!existingConn;
  return openDrawer({
    title: source.name,
    subtitle: `${titleCase(source.kind)} · ${source.description || ""}`,
    size: "md",
    view: {
      state: {
        conn: existingConn,
        enabled: existingConn ? !!existingConn.enabled : true,
        saving: false,
        testing: false,
        syncing: false,
        testResult: null,
        error: "",
        revealed: [],
        changed: false,
      },
      render: (s) => {
        const revealedSet = new Set(s.revealed);
        const conn = s.conn;
        return html`<div class="stack">
          ${source.compliance ? callout(
            source.kind === "assisted" ? "info" : "neutral",
            source.kind === "assisted" ? "shield" : "info",
            html`<strong>Compliance note:</strong> ${source.compliance}`,
          ) : ""}

          ${conn ? html`<dl class="kv">
            <dt>Status</dt><dd>${statusBadge(conn.enabled ? (conn.status || "connected") : "disabled")}</dd>
            <dt>Last sync</dt><dd>${timeCell(conn.last_sync_at)}</dd>
            <dt>Last success</dt><dd>${timeCell(conn.last_success_at)}</dd>
            ${source.supports_discovery ? html`<dt>Jobs found</dt><dd class="mono">${conn.jobs_found_total ?? 0}</dd>` : ""}
          </dl>` : ""}

          ${conn?.last_error ? html`<div class="queue-error" role="alert">${icon("alert", { size: 14 })} <span>${conn.last_error}</span></div>` : ""}

          ${source.kind === "assisted" && schema.length === 0 ? html`<div class="stack">
            <p class="small text-2">To stay compliant with platform terms, CareerBunker never scrapes ${source.name} or automates clicking Apply on your behalf.</p>
            <ul class="packet-instructions">
              <li>Turn on official ${source.name} job alert emails and route them through the <b>Email Alerts (IMAP)</b> connector.</li>
              <li>Or copy any job link and paste it into <b>Import job</b> on the Discovery page to score and track it.</li>
            </ul>
            <div class="row">
              <a class="btn btn-primary btn-sm" href="/app/discovery">${icon("plus", { size: 14 })} Import a job link</a>
              ${source.website ? html`<a class="btn btn-secondary btn-sm" href="${source.website}" target="_blank" rel="noopener noreferrer">${icon("external", { size: 14 })} Open ${source.name}</a>` : ""}
            </div>
          </div>` : html`<form data-submit="save" class="stack" novalidate>
            <label class="toggle-row">
              <span class="toggle-text">
                <span class="toggle-label">Enable ${source.name}</span>
                <span class="field-help">${source.supports_discovery ? "Include this source in automated discovery runs." : "Allow this channel to be used for operations."}</span>
              </span>
              <span class="switch"><input type="checkbox" name="enabled" ${attr("checked", s.enabled)} data-change="toggleEnabled" /><i></i></span>
            </label>

            ${schema.length === 0
              ? html`<p class="muted small">No additional configuration required. Toggle enabled and save to activate this source.</p>`
              : html`<div class="stack">${schema.map((f) => renderSchemaField(f, conn, revealedSet))}</div>`}

            ${s.error ? html`<p class="field-error" role="alert">${s.error}</p>` : ""}

            ${s.testResult ? callout(
              s.testResult.ok ? "success" : "danger",
              s.testResult.ok ? "checkCircle" : "alert",
              html`<div>
                <strong>${s.testResult.ok ? "Connection test succeeded" : "Connection test failed"}</strong>
                ${s.testResult.message ? html`<div>${s.testResult.message}</div>` : ""}
                ${s.testResult.sample?.length ? html`<div class="conn-sample-list">
                  ${s.testResult.sample.slice(0, 5).map((job) => html`<div class="conn-sample-item">
                    <span class="truncate"><b>${job.title}</b> <span class="muted">· ${job.company}</span></span>
                    ${job.url ? html`<a class="ops-fix" href="${job.url}" target="_blank" rel="noopener noreferrer">Link ${icon("external", { size: 11 })}</a>` : ""}
                  </div>`)}
                </div>` : ""}
              </div>`,
            ) : ""}

            <footer class="drawer-foot row-between" style="justify-content:space-between;flex-wrap:wrap">
              <div class="row">
                ${configured ? html`
                  <button type="button" class="${cx("btn btn-secondary btn-sm", s.testing && "loading")}" data-action="test">${icon("zap", { size: 14 })} Test</button>
                  ${source.supports_discovery ? html`<button type="button" class="${cx("btn btn-secondary btn-sm", s.syncing && "loading")}" data-action="sync">${icon("refresh", { size: 14 })} Sync now</button>` : ""}
                  <button type="button" class="btn btn-danger btn-sm" data-action="remove" aria-label="Delete connection">${icon("trash", { size: 14 })} Delete</button>
                ` : ""}
              </div>
              <div class="row">
                <button type="button" class="btn btn-ghost" data-action="cancel">Close</button>
                <button type="submit" class="${cx("btn btn-primary", s.saving && "loading")}">${icon("check", { size: 15 })} Save</button>
              </div>
            </footer>
          </form>`}
        </div>`;
      },
      actions: {
        cancel(e, el, v) { v.close(v.state.changed); },
        toggleEnabled(e, el, v) { v.set({ enabled: el.checked }); },
        toggleSecret(e, el, v) {
          const k = el.dataset.keyName;
          const set = new Set(v.state.revealed);
          if (set.has(k)) set.delete(k); else set.add(k);
          v.set({ revealed: Array.from(set) });
        },
        async save(e, form, data, v) {
          const config = {};
          const secrets = {};
          for (const f of schema) {
            if (isSecretField(f)) {
              const rawVal = data.secrets?.[f.key];
              if (rawVal !== undefined && rawVal !== null && String(rawVal).trim() !== "") {
                secrets[f.key] = String(rawVal);
              }
            } else {
              const val = data.config?.[f.key];
              if (val !== undefined) config[f.key] = val;
            }
          }
          const payload = { enabled: !!data.enabled, config };
          if (Object.keys(secrets).length) payload.secrets = secrets;

          v.set({ saving: true, error: "" });
          try {
            const saved = await api.put(`/connections/${source.key}`, payload);
            toast(`${source.name} saved`, "success");
            v.set({ saving: false, conn: saved, changed: true, revealed: [] });
          } catch (err) {
            v.set({ saving: false, error: validationText(err) });
          }
        },
        async test(e, el, v) {
          v.set({ testing: true, testResult: null });
          try {
            const res = await api.post(`/connections/${source.key}/test`);
            v.set({ testing: false, testResult: res });
          } catch (err) {
            v.set({ testing: false, testResult: { ok: false, message: err.message || "Test failed" } });
          }
        },
        async sync(e, el, v) {
          v.set({ syncing: true });
          try {
            await api.post(`/connections/${source.key}/sync`);
            toast(`Sync queued for ${source.name}`, "success");
            v.set({ syncing: false, changed: true });
          } catch (err) {
            v.set({ syncing: false });
            notifyError(err, "Could not start sync");
          }
        },
        async remove(e, el, v) {
          const ok = await confirmDialog({
            title: `Remove ${source.name}?`,
            message: "Saved configuration and encrypted credentials for this connector will be deleted.",
            confirmLabel: "Remove connection",
            danger: true,
          });
          if (!ok) return;
          try {
            await api.del(`/connections/${source.key}`);
            toast(`${source.name} removed`, "info");
            v.close(true);
          } catch (err) {
            notifyError(err, "Could not delete connection");
          }
        },
      },
    },
  });
}

export default function connectionsPage() {
  return {
    state: {
      loading: true,
      error: null,
      sources: [],
      connections: [],
      filter: "",
    },

    init(view) {
      return this.load(view);
    },

    async load(view) {
      view.set({ loading: !view.state.sources.length, error: null });
      try {
        const [srcRes, connRes] = await Promise.all([
          api.get("/connections/sources"),
          api.get("/connections"),
        ]);
        view.set({
          loading: false,
          sources: srcRes.items || [],
          connections: connRes.items || [],
        });
      } catch (err) {
        view.set({ loading: false, error: err });
      }
    },

    renderCard(source, conn) {
      const enabled = !!conn?.enabled;
      const isError = conn?.status === "error" || !!conn?.last_error;
      const isAssisted = source.kind === "assisted";
      const hasConfig = !!conn;
      const cardStatus = !hasConfig ? null : !enabled ? "disabled" : conn.status || "connected";

      return html`<article class="${cx("conn-card", enabled && !isError && "is-enabled", isError && "is-error", isAssisted && !hasConfig && "is-assisted")}" data-key="src-${source.key}">
        <div class="conn-card-head">
          <div class="conn-card-icon">${icon(sourceIcon(source), { size: 19 })}</div>
          <div class="grow">
            <div class="row-between">
              <span class="conn-card-title">${source.name}</span>
              ${cardStatus ? statusBadge(cardStatus) : badge(isAssisted ? "Assisted" : "Not configured", isAssisted ? "info" : "neutral")}
            </div>
            <div class="tiny mono muted">${titleCase(source.kind)}${source.supports_apply ? " · supports apply" : ""}${source.requires_config ? " · setup required" : ""}</div>
          </div>
        </div>

        <p class="small text-2 mt-0">${source.description || ""}</p>

        ${source.compliance && isAssisted ? html`<div class="conn-compliance">${source.compliance}</div>` : ""}

        ${conn ? html`<dl class="conn-card-stats">
          <div><dt>Last sync</dt><dd>${conn.last_sync_at ? timeAgo(conn.last_sync_at) : "Never"}</dd></div>
          <div><dt>${source.supports_discovery ? "Jobs found" : "Credentials"}</dt><dd>${source.supports_discovery ? (conn.jobs_found_total ?? 0) : (conn.secrets_set?.length ? `${conn.secrets_set.length} saved` : "None")}</dd></div>
        </dl>` : ""}

        ${conn?.last_error ? html`<div class="queue-error" role="alert">${icon("alert", { size: 13 })} <span class="clamp-2">${conn.last_error}</span></div>` : ""}

        <footer class="conn-card-foot">
          <div class="row">
            ${!isAssisted || source.config_schema?.length ? html`<label class="switch" title="${enabled ? "Disable" : "Enable"} ${source.name}">
              <input type="checkbox" aria-label="Enable ${source.name}" data-change="toggleSource" data-key-name="${source.key}" ${attr("checked", enabled)} />
              <i></i>
            </label>` : ""}
            ${hasConfig && source.supports_discovery ? html`<button type="button" class="btn btn-ghost btn-xs" data-action="sync" data-key-name="${source.key}" title="Sync now">${icon("refresh", { size: 13 })} Sync</button>` : ""}
            ${hasConfig ? html`<button type="button" class="btn btn-ghost btn-xs" data-action="test" data-key-name="${source.key}" title="Test connection">${icon("zap", { size: 13 })} Test</button>` : ""}
          </div>
          <div class="row">
            ${hasConfig ? html`<button type="button" class="icon-btn sm danger" data-action="remove" data-key-name="${source.key}" title="Delete connection" aria-label="Delete ${source.name}">${icon("trash", { size: 13 })}</button>` : ""}
            <button type="button" class="${cx("btn btn-sm", hasConfig ? "btn-secondary" : "btn-primary")}" data-action="configure" data-key-name="${source.key}">
              ${icon("settings", { size: 13 })} ${hasConfig ? "Configure" : isAssisted ? "How to use" : "Connect"}
            </button>
          </div>
        </footer>
      </article>`;
    },

    render(s) {
      const connMap = new Map(s.connections.map((c) => [c.source_key, c]));
      const enabledCount = s.connections.filter((c) => c.enabled).length;
      const errorCount = s.connections.filter((c) => c.status === "error" || !!c.last_error).length;
      const jobsTotal = s.connections.reduce((sum, c) => sum + (Number(c.jobs_found_total) || 0), 0);
      const q = s.filter.trim().toLowerCase();

      const filteredSources = q
        ? s.sources.filter((src) => `${src.name} ${src.key} ${src.kind} ${src.description || ""}`.toLowerCase().includes(q))
        : s.sources;

      const grouped = Object.fromEntries(GROUP_DEFS.map((g) => [g.key, []]));
      for (const src of filteredSources) {
        grouped[groupKeyFor(src)].push(src);
      }

      return html`<div>
        ${pageHeader({
          code: "SYS-01 · INTEGRATIONS",
          title: "Platform Connections",
          description: "Connect public job feeds, ATS boards, inbox alerts, and your own SMTP or webhook submission channels. Credentials are encrypted at rest and never returned.",
          actions: html`<button type="button" class="btn btn-secondary" data-action="reload">${icon("refresh", { size: 15 })} Refresh</button>`,
        })}

        <div class="stats">
          ${statCard({ label: "Catalog sources", value: s.sources.length, iconName: "plug" })}
          ${statCard({ label: "Active connections", value: enabledCount, iconName: "checkCircle", tone: enabledCount ? "success" : "" })}
          ${statCard({ label: "Errors", value: errorCount, iconName: "alert", tone: errorCount ? "warning" : "" })}
          ${statCard({ label: "Jobs discovered", value: jobsTotal.toLocaleString(), iconName: "radar" })}
        </div>

        <div class="filters">
          <div class="search-input">
            ${icon("search", { size: 15 })}
            <input name="q" value="${s.filter}" placeholder="Filter connectors by name, type, or description…" aria-label="Filter connections" data-input="search" data-debounce="120" />
          </div>
        </div>

        ${s.loading ? loading("Loading connector catalog") : s.error ? errorState(s.error) : filteredSources.length === 0 ? emptyState({
          iconName: "plug",
          title: "No connectors match your search",
          action: html`<button type="button" class="btn btn-secondary" data-action="clearSearch">Clear filter</button>`,
        }) : GROUP_DEFS.filter((g) => grouped[g.key].length > 0).map((g) => html`<section class="conn-group" data-key="cg-${g.key}">
          <header class="conn-group-head">
            <div>
              <span class="designation">${g.code}</span>
              <h2>${g.title}</h2>
              <p class="muted small mt-0">${g.desc}</p>
            </div>
            <span class="queue-group-count">${grouped[g.key].length}</span>
          </header>
          ${g.key === "assisted" ? callout("info", "shield", html`<strong>Compliance guarantee:</strong> LinkedIn, Indeed, and Wellfound are assisted-only. CareerBunker does not scrape these platforms or automate submitting on their sites — connect <b>Email Alerts (IMAP)</b> to ingest official alert emails or paste URLs on Discovery.`) : ""}
          <div class="conn-grid">
            ${grouped[g.key].map((src) => this.renderCard(src, connMap.get(src.key)))}
          </div>
        </section>`)}
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.load(v),
      search: (e, el, v) => v.set({ filter: el.value }),
      clearSearch: (e, el, v) => v.set({ filter: "" }),
      async configure(e, el, v) {
        const key = el.dataset.keyName;
        const source = v.state.sources.find((s) => s.key === key);
        if (!source) return;
        const conn = v.state.connections.find((c) => c.source_key === key) || null;
        const changed = await openConfigureDrawer(source, conn);
        if (changed) await v.load(v);
      },
      async toggleSource(e, el, v) {
        const key = el.dataset.keyName;
        const enabled = el.checked;
        try {
          await api.put(`/connections/${key}`, { enabled });
          toast(`${key} ${enabled ? "enabled" : "disabled"}`, "success", { timeout: 2200 });
          await v.load(v);
        } catch (err) {
          el.checked = !enabled;
          notifyError(err, "Could not update connection");
        }
      },
      async sync(e, el, v) {
        const key = el.dataset.keyName;
        await withBusy(el, async () => {
          try {
            await api.post(`/connections/${key}/sync`);
            toast(`Sync queued for ${key}`, "success");
            await v.load(v);
          } catch (err) {
            notifyError(err, "Could not start sync");
          }
        });
      },
      async test(e, el) {
        const key = el.dataset.keyName;
        await withBusy(el, async () => {
          try {
            const res = await api.post(`/connections/${key}/test`);
            toast(res.ok ? `${key}: ${res.message || "OK"}` : `${key}: ${res.message || "Test failed"}`, res.ok ? "success" : "error");
          } catch (err) {
            notifyError(err, "Test failed");
          }
        });
      },
      async remove(e, el, v) {
        const key = el.dataset.keyName;
        const ok = await confirmDialog({
          title: `Delete ${key} connection?`,
          message: "Saved settings and encrypted credentials will be removed.",
          confirmLabel: "Delete",
          danger: true,
        });
        if (!ok) return;
        await withBusy(el, async () => {
          try {
            await api.del(`/connections/${key}`);
            toast(`Removed ${key}`, "info");
            await v.load(v);
          } catch (err) {
            notifyError(err, "Could not remove connection");
          }
        });
      },
    },
  };
}
