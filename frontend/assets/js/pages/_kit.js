// Page-level helpers shared by the core pages (auth, onboarding, dossier, jobs).
// Kept separate from components/widgets.js so parallel page work never collides.
import { attr, cx, formData, html, mountView } from "../lib/dom.js";
import { icon } from "../components/icons.js";
import { openModal } from "../lib/ui.js";

// ── Errors ──────────────────────────────────────────────────────────────────
/** Human readable message for an ApiError (adds the first validation detail). */
export function errorText(err, fallback = "Something went wrong") {
  if (!err) return fallback;
  const fields = err.details?.fields;
  if (Array.isArray(fields) && fields.length) {
    const f = fields[0];
    const name = String(f.field || "").split(".").pop().replace(/_/g, " ");
    return `${err.message || fallback}${name ? ` — ${name}: ${f.message}` : `: ${f.message}`}`;
  }
  return err.message || fallback;
}

/** Danger callout rendering an error envelope (message + per-field issues). */
export function errorCallout(err) {
  if (!err) return "";
  const fields = Array.isArray(err.details?.fields) ? err.details.fields : [];
  return html`<div class="callout callout-danger" role="alert">${icon("alert", { size: 16 })}
    <div class="grow"><strong>${err.message || "Request failed"}</strong>
      ${fields.length ? html`<ul class="err-fields">${fields.map((f) => html`<li><span class="mono">${String(f.field || "").replace(/^body\./, "")}</span> ${f.message}</li>`)}</ul>` : ""}
      ${err.code === "plan_limit" ? html`<div class="small mt-2">Upgrade your plan in <a class="link" href="/app/settings">account settings</a> to raise this limit.</div>` : ""}
    </div></div>`;
}

export function callout(message, tone = "info", iconName = "info") {
  return html`<div class="callout ${tone !== "info" ? `callout-${tone}` : ""}">${icon(iconName, { size: 16 })}<div class="grow">${message}</div></div>`;
}

// ── Async button state (DOM-level so it never resets in-progress form input) ──
export async function withBusy(el, fn) {
  const btn = el?.closest?.("button, .btn") || null;
  if (btn) { btn.classList.add("loading"); btn.setAttribute("disabled", ""); btn.setAttribute("aria-busy", "true"); }
  try {
    return await fn();
  } finally {
    if (btn) { btn.classList.remove("loading"); btn.removeAttribute("disabled"); btn.removeAttribute("aria-busy"); }
  }
}

// ── Verification flags ──────────────────────────────────────────────────────
export function verifyFlag(verified, { short = false } = {}) {
  return html`<span class="${cx("verify-flag", verified ? "verified" : "unverified")}" title="${verified ? "Confirmed by you" : "Imported or AI-drafted — confirm before it can be used in applications"}">${icon(verified ? "check" : "alert", { size: 11 })}${short ? "" : verified ? "Verified" : "Unverified"}</span>`;
}

// ── Path utilities for two-way bound editors ────────────────────────────────
export function getPath(obj, path) {
  return String(path).split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj);
}

export function setPath(obj, path, value) {
  const parts = String(path).split(".");
  let o = obj;
  parts.slice(0, -1).forEach((k, i) => {
    if (o[k] == null || typeof o[k] !== "object") o[k] = /^\d+$/.test(parts[i + 1]) ? [] : {};
    o = o[k];
  });
  o[parts.at(-1)] = value;
}

/** Read a bound element's value honoring data-kind = list|lines|number|bool|nullable. */
export function readBound(el) {
  const kind = el.dataset.kind;
  let v = el.type === "checkbox" ? el.checked : el.value;
  if (kind === "list") v = String(v).split(/[\n,]/).map((s) => s.trim()).filter(Boolean);
  else if (kind === "lines") v = String(v).split("\n").map((s) => s.trim()).filter(Boolean);
  else if (kind === "number") v = v === "" ? null : Number(v);
  else if (kind === "bool") v = v === "" ? null : v === "true" || v === true;
  else if (kind === "nullable") v = v === "" ? null : v;
  else if (kind === "month") v = v ? `${v}-01` : null;
  return v;
}

export const listText = (arr) => (Array.isArray(arr) ? arr.join(", ") : arr || "");
export const linesText = (arr) => (Array.isArray(arr) ? arr.join("\n") : arr || "");
export const dateValue = (v) => (v ? String(v).slice(0, 10) : "");
export const monthValue = (v) => (v ? String(v).slice(0, 7) : "");
export const clone = (v) => (v == null ? v : JSON.parse(JSON.stringify(v)));

export function debounce(fn, ms = 300) {
  let t = null;
  const d = (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
  d.cancel = () => clearTimeout(t);
  d.flush = (...args) => { clearTimeout(t); return fn(...args); };
  return d;
}

/** Date range label for profile/resume entries. */
export function dateRange(start, end, current) {
  const f = (v) => {
    if (!v) return "";
    const s = String(v);
    if (/^\d{4}-\d{2}/.test(s)) {
      const d = new Date(`${s.slice(0, 7)}-01T00:00:00`);
      return Number.isNaN(d.getTime()) ? s : d.toLocaleDateString(undefined, { month: "short", year: "numeric" });
    }
    return s;
  };
  const a = f(start), b = current ? "Present" : f(end);
  return a && b ? `${a} – ${b}` : a || b || "";
}

// ── Passwords ───────────────────────────────────────────────────────────────
export function passwordStrength(pw = "") {
  const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((r) => r.test(pw)).length;
  const lengthOk = pw.length >= 10;
  let score = 0;
  if (pw.length >= 6) score++;
  if (lengthOk) score++;
  if (classes >= 3) score++;
  if (lengthOk && classes >= 3 && pw.length >= 14) score++;
  const ok = lengthOk && classes >= 3;
  const label = !pw ? "" : ok ? (score >= 4 ? "Strong" : "Good") : score <= 1 ? "Too weak" : "Weak";
  return { score, ok, lengthOk, classes, label };
}

export function strengthMeter(pw = "") {
  const s = passwordStrength(pw);
  return html`<div class="${cx("pw-meter", `pw-${s.score}`, s.ok && "pw-ok")}" aria-live="polite">
    <div class="pw-bars">${[0, 1, 2, 3].map((i) => html`<i class="${i < s.score ? "on" : ""}"></i>`)}</div>
    <div class="pw-rules">
      <span class="${s.lengthOk ? "ok" : ""}">${icon(s.lengthOk ? "check" : "minus", { size: 11 })} 10+ characters</span>
      <span class="${s.classes >= 3 ? "ok" : ""}">${icon(s.classes >= 3 ? "check" : "minus", { size: 11 })} 3 of: lower, upper, digit, symbol</span>
      ${s.label ? html`<b class="pw-label">${s.label}</b>` : ""}
    </div>
  </div>`;
}

/** Password input that morph never touches (value stays out of the DOM attributes). */
export function passwordField({ label, name, autocomplete = "current-password", required = true, meter = false, placeholder = "" }) {
  return html`<label class="field">
    <span class="field-label">${label}${required ? html`<i class="req">*</i>` : ""}</span>
    <span class="pw-wrap">
      <input type="password" name="${name}" autocomplete="${autocomplete}" placeholder="${placeholder}" ${attr("required", required)} data-morph-skip ${attr("data-input", meter ? "pwMeter" : "")} data-debounce="0" />
      <button type="button" class="icon-btn sm pw-toggle" data-action="togglePw" aria-label="Show password" title="Show / hide">${icon("eye", { size: 16 })}</button>
    </span>
    ${meter ? html`<span class="pw-meter-slot" data-morph-skip>${strengthMeter("")}</span>` : ""}
  </label>`;
}

/** Shared actions for passwordField: spread into a view's `actions`. */
export const passwordActions = {
  togglePw(e, el) {
    const input = el.parentElement.querySelector("input");
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    el.setAttribute("aria-label", show ? "Hide password" : "Show password");
    el.classList.toggle("on", show);
  },
  pwMeter(e, el) {
    const slot = el.closest(".field")?.querySelector(".pw-meter-slot");
    if (slot) slot.innerHTML = String(strengthMeter(el.value));
  },
};

// ── Generic form modal ──────────────────────────────────────────────────────
/**
 * formModal({ title, initial, fields: (draft) => html, onSubmit: async (data, draft) => result })
 * Resolves with onSubmit's result, or undefined if dismissed. Inputs are re-rendered from the
 * merged draft so a failed submit never loses what the user typed.
 */
export function formModal({ title, subtitle = "", size = "md", initial = {}, fields, onSubmit, submitLabel = "Save", danger = false, note = "" }) {
  const view = {
    state: { draft: clone(initial) || {}, error: null },
    render: (s) => html`<form data-submit="submit" class="stack" novalidate>
      ${note ? html`<div>${note}</div>` : ""}
      ${fields(s.draft, s)}
      ${errorCallout(s.error)}
      <footer class="modal-foot">
        <button type="button" class="btn btn-ghost" data-action="cancel">Cancel</button>
        <button type="submit" class="btn ${danger ? "btn-danger" : "btn-primary"}">${submitLabel}</button>
      </footer>
    </form>`,
    actions: {
      cancel() { view.close(undefined); },
      async submit(e, form) {
        const required = Array.from(form.querySelectorAll("[required]")).find((i) => !String(i.value || "").trim());
        const data = formData(form);
        view.set({ draft: { ...view.state.draft, ...data }, error: null });
        if (required) {
          view.set({ error: { message: `${required.closest(".field")?.querySelector(".field-label")?.textContent?.replace("*", "").trim() || "A required field"} is required.` } });
          setTimeout(() => required.focus(), 30);
          return;
        }
        const btn = form.querySelector("button[type=submit]");
        try {
          const result = await withBusy(btn, () => onSubmit(data, view.state.draft));
          view.close(result === undefined ? true : result);
        } catch (err) {
          view.set({ error: err });
        }
      },
      ...passwordActions,
    },
  };
  return openModal({ title, subtitle, size, view });
}

// ── Dropdown menu (native <details>) ────────────────────────────────────────
export function dropdown({ label, iconName = "", items = [], cls = "", btnCls = "btn btn-secondary btn-sm", align = "right" }) {
  return html`<details class="${cx("dropdown", `dropdown-${align}`, cls)}">
    <summary class="${btnCls}">${iconName ? icon(iconName, { size: 15 }) : ""}${label}${icon("chevronDown", { size: 13 })}</summary>
    <div class="menu" role="menu">${items.filter(Boolean).map((it) => it === "-" ? html`<hr />` : html`<button type="button" class="${cx("menu-item", it.danger && "danger")}" role="menuitem" data-action="${it.action}" ${attr("data-value", it.value)} ${attr("data-id", it.id)}>${it.icon ? icon(it.icon, { size: 15 }) : ""}${it.label}</button>`)}</div>
  </details>`;
}

/** Close any open <details> dropdown inside root (call after a menu action). */
export function closeDropdowns(root = document) {
  root.querySelectorAll("details.dropdown[open]").forEach((d) => d.removeAttribute("open"));
}

// Close dropdowns on outside click / Escape (installed once).
if (!window.__cbDropdowns) {
  window.__cbDropdowns = true;
  document.addEventListener("click", (e) => {
    document.querySelectorAll("details.dropdown[open]").forEach((d) => { if (!d.contains(e.target) || e.target.closest(".menu-item")) d.removeAttribute("open"); });
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDropdowns(); });
}

export const EXPORT_FORMATS = [
  { value: "pdf", label: "PDF (ATS-safe text)", icon: "file" },
  { value: "docx", label: "Word (.docx)", icon: "file" },
  { value: "txt", label: "Plain text (.txt)", icon: "file" },
  { value: "md", label: "Markdown (.md)", icon: "code" },
  { value: "json", label: "JSON (structured)", icon: "code" },
];

/** Mount a small standalone view (used for nested widgets inside modals). */
export const mount = mountView;

export const firstName = (user) => String(user?.full_name || "").trim().split(/\s+/)[0] || "";
