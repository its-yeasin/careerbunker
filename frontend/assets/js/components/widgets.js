// Shared presentational widgets. All return SafeHTML via html``.
import { attr, cx, html, raw } from "../lib/dom.js";
import { statusLabel, titleCase } from "../lib/format.js";
import { icon } from "./icons.js";

// ── Page scaffolding ────────────────────────────────────────────────────────
/** Page header with mono "designation" code, title, description and right-side actions. */
export function pageHeader({ code = "", title, description = "", actions = "" }) {
  return html`<header class="page-head">
    <div class="page-head-text">
      ${code ? html`<div class="designation">${code}</div>` : ""}
      <h1>${title}</h1>
      ${description ? html`<p class="page-desc">${description}</p>` : ""}
    </div>
    ${actions ? html`<div class="page-actions">${actions}</div>` : ""}
  </header>`;
}

export function panel({ title = "", code = "", actions = "", body, cls = "", flush = false }) {
  return html`<section class="${cx("panel", flush && "panel-flush", cls)}">
    ${title || actions ? html`<header class="panel-head"><div>${code ? html`<span class="designation">${code}</span>` : ""}<h3>${title}</h3></div>${actions ? html`<div class="panel-actions">${actions}</div>` : ""}</header>` : ""}
    <div class="panel-body">${body}</div>
  </section>`;
}

export function statCard({ label, value, delta = "", hint = "", iconName = "", tone = "", href = "" }) {
  const inner = html`<div class="stat-top"><span class="stat-label">${label}</span>${iconName ? icon(iconName, { size: 16, cls: "stat-icon" }) : ""}</div>
    <div class="stat-value">${value}</div>
    ${delta || hint ? html`<div class="stat-foot">${delta ? html`<span class="delta ${String(delta).startsWith("-") ? "down" : "up"}">${delta}</span>` : ""}<span class="muted">${hint}</span></div>` : ""}`;
  return href
    ? html`<a class="${cx("stat-card", tone && `tone-${tone}`)}" href="${href}">${inner}</a>`
    : html`<div class="${cx("stat-card", tone && `tone-${tone}`)}">${inner}</div>`;
}

export function emptyState({ iconName = "radar", title, message = "", action = "" }) {
  return html`<div class="empty-state">
    <div class="empty-icon">${icon(iconName, { size: 28 })}</div>
    <h3>${title}</h3>
    ${message ? html`<p>${message}</p>` : ""}
    ${action ? html`<div class="empty-action">${action}</div>` : ""}
  </div>`;
}

export function loading(label = "Loading") {
  return html`<div class="loading-block" aria-busy="true"><span class="scanline"></span><span class="mono muted">${label}…</span></div>`;
}

export function skeletonRows(n = 5) {
  return html`<div class="skeleton-list">${Array.from({ length: n }, () => html`<div class="skeleton-row"><span></span><span></span><span></span></div>`)}</div>`;
}

export function errorState(err, retryAction = "reload") {
  return html`<div class="empty-state error">
    <div class="empty-icon">${icon("alert", { size: 28 })}</div>
    <h3>Couldn't load this view</h3>
    <p>${err?.message || "Unknown error"}</p>
    <div class="empty-action"><button class="btn btn-secondary" data-action="${retryAction}">${icon("refresh", { size: 16 })} Retry</button></div>
  </div>`;
}

// ── Badges & indicators ─────────────────────────────────────────────────────
const STATUS_TONES = {
  new: "info", viewed: "neutral", saved: "accent", shortlisted: "accent", queued: "warning", applied: "success",
  dismissed: "neutral", archived: "neutral", draft: "neutral", pending_approval: "warning", approved: "info",
  submitting: "info", needs_manual_action: "accent", submitted: "success", failed: "danger", interviewing: "info",
  offer: "success", accepted: "success", rejected: "danger", withdrawn: "neutral", succeeded: "success",
  running: "info", partial: "warning", queued_task: "neutral", dead: "danger", connected: "success",
  error: "danger", disabled: "neutral", needs_attention: "warning", pending: "neutral", passed: "success",
  cancelled: "neutral", rescheduled: "warning", received: "info", negotiating: "warning", declined: "neutral", expired: "neutral",
  info: "info", warning: "warning", critical: "danger", success: "success",
};

export function badge(text, tone = "neutral", { dot = false, cls = "" } = {}) {
  return html`<span class="${cx("badge", `badge-${tone}`, cls)}">${dot ? html`<i class="dot"></i>` : ""}${text}</span>`;
}

export const statusBadge = (status) => badge(statusLabel(status), STATUS_TONES[status] || "neutral", { dot: true });

export function priorityBadge(p) {
  if (!p || p === "normal") return "";
  return badge(titleCase(p), { low: "neutral", high: "warning", urgent: "danger" }[p] || "neutral");
}

export function scoreTone(score) {
  if (score >= 85) return "elite";
  if (score >= 70) return "strong";
  if (score >= 55) return "fair";
  return "weak";
}

/** Segmented 10-bar score gauge with numeric readout. */
export function scoreGauge(score, { size = "md", label = true } = {}) {
  const s = Math.max(0, Math.min(100, Math.round(score || 0)));
  const filled = Math.round(s / 10);
  return html`<span class="${cx("score-gauge", `score-${size}`, `score-${scoreTone(s)}`)}" title="Match score ${s}/100">
    <span class="score-bars">${Array.from({ length: 10 }, (_, i) => html`<i class="${i < filled ? "on" : ""}"></i>`)}</span>
    ${label ? html`<b class="score-num">${s}</b>` : ""}
  </span>`;
}

/** Circular score for detail views. */
export function scoreRing(score, size = 76) {
  const s = Math.max(0, Math.min(100, Math.round(score || 0)));
  const r = (size - 10) / 2;
  const c = 2 * Math.PI * r;
  return html`<span class="${cx("score-ring", `score-${scoreTone(s)}`)}" style="width:${size}px;height:${size}px">
    <svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
      <circle cx="${size / 2}" cy="${size / 2}" r="${r}" class="ring-track"/>
      <circle cx="${size / 2}" cy="${size / 2}" r="${r}" class="ring-value" stroke-dasharray="${c}" stroke-dashoffset="${c * (1 - s / 100)}" transform="rotate(-90 ${size / 2} ${size / 2})"/>
    </svg><b>${s}</b></span>`;
}

export function chips(items = [], { tone = "", max = 0, cls = "" } = {}) {
  const list = max ? items.slice(0, max) : items;
  const extra = max && items.length > max ? items.length - max : 0;
  return html`<span class="${cx("chips", cls)}">${list.map((t) => html`<span class="${cx("chip", tone && `chip-${tone}`)}">${t}</span>`)}${extra ? html`<span class="chip chip-more">+${extra}</span>` : ""}</span>`;
}

export function avatar(name, { size = 32, src = "" } = {}) {
  const init = String(name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]).join("").toUpperCase() || "?";
  return src
    ? html`<img class="avatar" src="${src}" alt="" width="${size}" height="${size}" style="width:${size}px;height:${size}px" loading="lazy" referrerpolicy="no-referrer" />`
    : html`<span class="avatar" style="width:${size}px;height:${size}px;font-size:${Math.round(size * 0.38)}px">${init}</span>`;
}

/** Company logo with monogram fallback. */
export function companyLogo(name, src, size = 40) {
  const init = String(name || "?").replace(/[^A-Za-z0-9 ]/g, "").split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]).join("").toUpperCase() || "•";
  return html`<span class="company-logo" style="width:${size}px;height:${size}px">${src ? html`<img src="${src}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()" />` : ""}<span>${init}</span></span>`;
}

// ── Navigation widgets ──────────────────────────────────────────────────────
export function tabs(items, active, action = "tab") {
  return html`<nav class="tabs" role="tablist">${items.map((t) => {
    const key = typeof t === "string" ? t : t.key;
    const label = typeof t === "string" ? titleCase(t) : t.label;
    const count = typeof t === "object" && t.count !== undefined ? html`<span class="tab-count">${t.count}</span>` : "";
    return html`<button role="tab" class="${cx("tab", key === active && "active")}" aria-selected="${key === active}" data-action="${action}" data-value="${key}">${label}${count}</button>`;
  })}</nav>`;
}

export function segmented(items, active, action) {
  return html`<div class="segmented">${items.map(({ key, label }) => html`<button class="${cx(key === active && "active")}" data-action="${action}" data-value="${key}">${label}</button>`)}</div>`;
}

export function pagination({ page, pages, total }, action = "page") {
  if (!pages || pages <= 1) return total !== undefined ? html`<div class="pagination"><span class="muted mono">${total} total</span></div>` : "";
  const btn = (p, label, disabled = false, active = false) =>
    html`<button class="${cx("page-btn", active && "active")}" data-action="${action}" data-value="${p}" ${attr("disabled", disabled)}>${label}</button>`;
  const nums = [];
  for (let p = Math.max(1, page - 2); p <= Math.min(pages, page + 2); p++) nums.push(btn(p, p, false, p === page));
  return html`<div class="pagination"><span class="muted mono">${total} total</span><div class="page-btns">
    ${btn(page - 1, icon("chevronLeft", { size: 14 }), page <= 1)}${nums}${btn(page + 1, icon("chevronRight", { size: 14 }), page >= pages)}
  </div></div>`;
}

// ── Form fields ─────────────────────────────────────────────────────────────
export function field({ label, name, value = "", type = "text", placeholder = "", help = "", required = false, dataType = "", cls = "", attrs = "", min, max, step }) {
  return html`<label class="${cx("field", cls)}">
    <span class="field-label">${label}${required ? html`<i class="req">*</i>` : ""}</span>
    <input type="${type}" name="${name}" value="${value ?? ""}" placeholder="${placeholder}" ${attr("required", required)} ${attr("data-type", dataType)} ${attr("min", min)} ${attr("max", max)} ${attr("step", step)} ${raw(attrs)} />
    ${help ? html`<span class="field-help">${help}</span>` : ""}
  </label>`;
}

export function textarea({ label, name, value = "", rows = 4, placeholder = "", help = "", dataType = "", cls = "", required = false }) {
  return html`<label class="${cx("field", cls)}">
    <span class="field-label">${label}${required ? html`<i class="req">*</i>` : ""}</span>
    <textarea name="${name}" rows="${rows}" placeholder="${placeholder}" ${attr("data-type", dataType)} ${attr("required", required)}>${value ?? ""}</textarea>
    ${help ? html`<span class="field-help">${help}</span>` : ""}
  </label>`;
}

/** options: [{value, label}] or ["a","b"] */
export function select({ label, name, value = "", options = [], help = "", dataType = "", cls = "", placeholder = "" }) {
  const opts = options.map((o) => (typeof o === "object" ? o : { value: o, label: titleCase(o) }));
  return html`<label class="${cx("field", cls)}">
    ${label ? html`<span class="field-label">${label}</span>` : ""}
    <select name="${name}" ${attr("data-type", dataType)}>
      ${placeholder ? html`<option value="">${placeholder}</option>` : ""}
      ${opts.map((o) => html`<option value="${o.value}" ${attr("selected", String(o.value) === String(value ?? ""))}>${o.label}</option>`)}
    </select>
    ${help ? html`<span class="field-help">${help}</span>` : ""}
  </label>`;
}

export function toggle({ label, name, checked = false, help = "", disabled = false, change = "" }) {
  return html`<label class="${cx("toggle-row", disabled && "disabled")}">
    <span class="toggle-text"><span class="toggle-label">${label}</span>${help ? html`<span class="field-help">${help}</span>` : ""}</span>
    <span class="switch"><input type="checkbox" name="${name}" ${attr("checked", !!checked)} ${attr("disabled", disabled)} ${attr("data-change", change)} /><i></i></span>
  </label>`;
}

/** Tri-state yes/no/unknown select bound to data-type="bool". */
export function yesNo({ label, name, value, help = "" }) {
  const v = value === true ? "true" : value === false ? "false" : "";
  return select({ label, name, value: v, dataType: "bool", help, options: [{ value: "", label: "Not specified" }, { value: "true", label: "Yes" }, { value: "false", label: "No" }] });
}

/** Comma/newline list input (data-type="list") with chip preview handled by CSS. */
export function listField({ label, name, values = [], placeholder = "", help = "", rows = 2 }) {
  return textarea({ label, name, value: (values || []).join(", "), rows, placeholder, help: help || "Separate with commas", dataType: "list" });
}

// ── Charts (pure SVG) ───────────────────────────────────────────────────────
/** Bar chart: data = [{label, value, value2?}] */
export function barChart(data = [], { height = 140, keys = ["value"], labels = [] } = {}) {
  if (!data.length) return html`<div class="chart-empty muted mono">NO DATA YET</div>`;
  const max = Math.max(1, ...data.flatMap((d) => keys.map((k) => d[k] || 0)));
  const w = 100 / data.length;
  const bars = data.map((d, i) => keys.map((k, j) => {
    const h = ((d[k] || 0) / max) * (height - 22);
    const bw = (w * 0.7) / keys.length;
    const x = i * w + w * 0.15 + j * bw;
    return raw(`<rect class="bar bar-${j}" x="${x}%" y="${height - 18 - h}" width="${bw}%" height="${Math.max(h, d[k] ? 2 : 0)}"><title>${d.label}: ${d[k] || 0}</title></rect>`);
  }));
  const ticks = data.map((d, i) => (data.length <= 16 || i % Math.ceil(data.length / 8) === 0 ? raw(`<text x="${i * w + w / 2}%" y="${height - 4}" text-anchor="middle">${d.label}</text>`) : ""));
  return html`<div class="chart"><svg width="100%" height="${height}" class="bar-chart" preserveAspectRatio="none">
    <line x1="0" x2="100%" y1="${height - 18}" y2="${height - 18}" class="axis"/>${bars}${ticks}</svg>
    ${labels.length ? html`<div class="chart-legend">${labels.map((l, j) => html`<span><i class="legend-swatch bar-${j}"></i>${l}</span>`)}</div>` : ""}</div>`;
}

/** Horizontal distribution bars: items = [{label, value, tone?}] */
export function hbars(items = [], { total = null } = {}) {
  const max = total ?? Math.max(1, ...items.map((i) => i.value || 0));
  return html`<div class="hbars">${items.map((i) => html`<div class="hbar"><span class="hbar-label">${i.label}</span>
    <span class="hbar-track"><i class="${cx("hbar-fill", i.tone && `tone-${i.tone}`)}" style="width:${Math.max(2, ((i.value || 0) / max) * 100)}%"></i></span>
    <span class="hbar-value mono">${i.value || 0}</span></div>`)}</div>`;
}

export function sparkline(values = [], { width = 120, height = 32 } = {}) {
  if (values.length < 2) return "";
  const max = Math.max(1, ...values);
  const step = width / (values.length - 1);
  const pts = values.map((v, i) => `${(i * step).toFixed(1)},${(height - 2 - (v / max) * (height - 4)).toFixed(1)}`).join(" ");
  return raw(`<svg class="sparkline" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}"><polyline points="${pts}" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>`);
}

export function keyValue(rows = []) {
  return html`<dl class="kv">${rows.filter((r) => r && r[1] !== undefined && r[1] !== null && r[1] !== "").map(([k, v]) => html`<dt>${k}</dt><dd>${v}</dd>`)}</dl>`;
}

export function progressBar(value, { tone = "", label = "" } = {}) {
  const v = Math.max(0, Math.min(100, Math.round(value || 0)));
  return html`<div class="progress" title="${label || `${v}%`}"><i class="${cx("progress-fill", tone && `tone-${tone}`)}" style="width:${v}%"></i></div>`;
}

export function hazard(cls = "") {
  return html`<div class="${cx("hazard", cls)}" aria-hidden="true"></div>`;
}

export function kbd(k) {
  return html`<kbd>${k}</kbd>`;
}
