// Overlay UI primitives: toasts, modals, confirm dialogs and side drawers.
import { escapeHtml, html, mountView } from "./dom.js";
import { icon } from "../components/icons.js";

// ── Toasts ──────────────────────────────────────────────────────────────────
function toastRoot() {
  let root = document.getElementById("toasts");
  if (!root) {
    root = document.createElement("div");
    root.id = "toasts";
    root.setAttribute("role", "status");
    root.setAttribute("aria-live", "polite");
    document.body.appendChild(root);
  }
  return root;
}

export function toast(message, type = "info", { timeout = 4200, action } = {}) {
  const el = document.createElement("div");
  el.className = `toast toast-${type}`;
  const ic = { success: "checkCircle", error: "alert", warning: "alert", info: "info" }[type] || "info";
  el.innerHTML = `${icon(ic, { size: 16 })}<span class="toast-msg">${escapeHtml(message)}</span>${action ? `<button class="toast-action">${escapeHtml(action.label)}</button>` : ""}<button class="toast-close" aria-label="Dismiss">${icon("x", { size: 14 })}</button>`;
  const close = () => { el.classList.add("leaving"); setTimeout(() => el.remove(), 180); };
  el.querySelector(".toast-close").onclick = close;
  if (action) el.querySelector(".toast-action").onclick = () => { action.onClick(); close(); };
  toastRoot().appendChild(el);
  if (timeout) setTimeout(close, timeout);
  return close;
}

export const notifyError = (err, fallback = "Something went wrong") => toast(err?.message || fallback, "error", { timeout: 6500 });

// ── Modal ───────────────────────────────────────────────────────────────────
/**
 * openModal({ title, size: "sm|md|lg|xl", view })  → Promise resolved with view.close(value)
 * `view` is a mountView-compatible object; it receives `view.close(value)`.
 * Or pass `body` (SafeHTML) + `actions` for simple dialogs.
 */
export function openModal({ title, subtitle = "", size = "md", view, body, footer, dismissible = true, kind = "modal" }) {
  return new Promise((resolve) => {
    const prevFocus = document.activeElement;
    const backdrop = document.createElement("div");
    backdrop.className = `overlay overlay-${kind}`;
    backdrop.innerHTML = `<div class="${kind} ${kind}-${size}" role="dialog" aria-modal="true" aria-label="${escapeHtml(title || "")}">
        <header class="${kind}-head"><div><h2>${escapeHtml(title || "")}</h2>${subtitle ? `<p class="muted">${escapeHtml(subtitle)}</p>` : ""}</div>
        ${dismissible ? `<button class="icon-btn" data-close aria-label="Close">${icon("x")}</button>` : ""}</header>
        <div class="${kind}-body"></div></div>`;
    document.body.appendChild(backdrop);
    document.body.classList.add("no-scroll");
    requestAnimationFrame(() => backdrop.classList.add("open"));
    const bodyEl = backdrop.querySelector(`.${kind}-body`);
    let mounted = null;
    const close = (value) => {
      mounted?.destroy?.();
      backdrop.classList.remove("open");
      document.removeEventListener("keydown", onKey);
      setTimeout(() => {
        backdrop.remove();
        if (!document.querySelector(".overlay")) document.body.classList.remove("no-scroll");
        prevFocus?.focus?.();
      }, 160);
      resolve(value);
    };
    const onKey = (e) => { if (e.key === "Escape" && dismissible && backdrop === Array.from(document.querySelectorAll(".overlay")).at(-1)) close(undefined); };
    document.addEventListener("keydown", onKey);
    backdrop.addEventListener("mousedown", (e) => { if (e.target === backdrop && dismissible) close(undefined); });
    backdrop.querySelector("[data-close]")?.addEventListener("click", () => close(undefined));
    if (view) {
      view.close = close;
      mounted = mountView(bodyEl, view);
    } else {
      bodyEl.innerHTML = String(body || "") + (footer ? `<footer class="${kind}-foot">${footer}</footer>` : "");
      bodyEl.addEventListener("click", (e) => {
        const b = e.target.closest("[data-resolve]");
        if (b) close(b.dataset.resolve === "true" ? true : b.dataset.resolve === "false" ? false : b.dataset.resolve);
      });
    }
    setTimeout(() => backdrop.querySelector("input:not([type=hidden]), textarea, select, button.btn-primary")?.focus(), 60);
  });
}

export const openDrawer = (opts) => openModal({ ...opts, kind: "drawer", size: opts.size || "lg" });

export function confirmDialog({ title = "Are you sure?", message = "", confirmLabel = "Confirm", danger = false, cancelLabel = "Cancel" } = {}) {
  return openModal({
    title,
    size: "sm",
    body: html`<p class="confirm-msg">${message}</p>`,
    footer: String(html`<button class="btn btn-ghost" data-resolve="false">${cancelLabel}</button>
      <button class="btn ${danger ? "btn-danger" : "btn-primary"}" data-resolve="true">${confirmLabel}</button>`),
  }).then((v) => v === true);
}

/** Simple prompt dialog returning the entered string (or null). */
export function promptDialog({ title, label, value = "", placeholder = "", confirmLabel = "Save", multiline = false }) {
  return openModal({
    title,
    size: "sm",
    view: {
      render: () => html`<form data-submit="ok" class="stack">
        <label class="field"><span class="field-label">${label}</span>
          ${multiline ? html`<textarea name="v" rows="5" placeholder="${placeholder}">${value}</textarea>` : html`<input name="v" value="${value}" placeholder="${placeholder}" />`}
        </label>
        <footer class="modal-foot"><button type="button" class="btn btn-ghost" data-action="cancel">Cancel</button><button class="btn btn-primary">${confirmLabel}</button></footer>
      </form>`,
      actions: {
        ok(e, form, view, data) { view.close(data.v); },
        cancel(e, el, view) { view.close(null); },
      },
    },
  }).then((v) => (v === undefined ? null : v));
}

/** Copy text to clipboard with feedback. */
export async function copyText(text, label = "Copied to clipboard") {
  try {
    await navigator.clipboard.writeText(text);
    toast(label, "success", { timeout: 1800 });
  } catch {
    const ta = Object.assign(document.createElement("textarea"), { value: text });
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    toast(label, "success", { timeout: 1800 });
  }
}
