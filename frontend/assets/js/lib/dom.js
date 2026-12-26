// CareerBunker micro view layer — escaped HTML templates, DOM morphing and
// delegated actions. No build step, no third-party runtime.
//
//   const view = {
//     state: { count: 0 },
//     render: (s) => html`<button data-action="inc">${s.count}</button>`,
//     actions: { inc(ev, el, view) { view.set({ count: view.state.count + 1 }) } },
//   }
//   mountView(container, view)
//
// Supported delegated hooks (on the element or an ancestor):
//   data-action="name"           click → actions.name(event, el, view)
//   <form data-submit="name">    submit (prevented) → actions.name(event, form, view, formObject)
//   data-change="name"           change → actions.name(event, el, view)
//   data-input="name"            input (debounced 250ms) → actions.name(event, el, view)
//   data-key="..."               stable identity for list items while morphing

export class SafeHTML {
  constructor(value) { this.value = value; }
  toString() { return this.value; }
}

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;", "`": "&#96;" };
export const escapeHtml = (v) => String(v ?? "").replace(/[&<>"'`]/g, (c) => ESC[c]);

function stringify(v) {
  if (v === null || v === undefined || v === false) return "";
  if (v instanceof SafeHTML) return v.value;
  if (Array.isArray(v)) return v.map(stringify).join("");
  return escapeHtml(v);
}

/** Tagged template: interpolations are escaped unless they are SafeHTML (or arrays of them). */
export function html(strings, ...values) {
  let out = "";
  strings.forEach((s, i) => { out += s + (i < values.length ? stringify(values[i]) : ""); });
  return new SafeHTML(out);
}

/** Mark trusted markup as safe (use only for sanitized/own content). */
export const raw = (s) => new SafeHTML(String(s ?? ""));

/** Conditional helper: when(cond, () => html`...`, () => html`...`) */
export const when = (cond, a, b) => (cond ? (typeof a === "function" ? a() : a) : b ? (typeof b === "function" ? b() : b) : "");

export const cx = (...parts) => parts.flat().filter(Boolean).join(" ");

export const attr = (name, value) => (value === false || value == null ? "" : value === true ? raw(name) : raw(`${name}="${escapeHtml(value)}"`));

// ── Morphing ────────────────────────────────────────────────────────────────
function sameNode(a, b) {
  if (a.nodeType !== b.nodeType) return false;
  if (a.nodeType !== 1) return true;
  if (a.tagName !== b.tagName) return false;
  const ka = a.getAttribute("data-key"), kb = b.getAttribute("data-key");
  if (ka || kb) return ka === kb;
  if (a.id || b.id) return a.id === b.id;
  return true;
}

function syncAttributes(from, to) {
  for (const { name } of Array.from(from.attributes)) if (!to.hasAttribute(name)) from.removeAttribute(name);
  for (const { name, value } of Array.from(to.attributes)) if (from.getAttribute(name) !== value) from.setAttribute(name, value);
}

function morphNode(from, to) {
  if (from.nodeType === 3 || from.nodeType === 8) {
    if (from.nodeValue !== to.nodeValue) from.nodeValue = to.nodeValue;
    return;
  }
  if (from.hasAttribute && from.hasAttribute("data-morph-skip")) return;
  syncAttributes(from, to);
  const tag = from.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
    const active = document.activeElement === from;
    if (tag === "INPUT" && (from.type === "checkbox" || from.type === "radio")) {
      from.checked = to.hasAttribute("checked");
    } else if (!active) {
      const next = tag === "TEXTAREA" ? to.value : to.getAttribute("value") ?? "";
      if (tag === "SELECT") {
        morphChildren(from, to);
        const sel = Array.from(to.options).find((o) => o.hasAttribute("selected"));
        if (sel) from.value = sel.value;
        return;
      }
      if (from.value !== next) from.value = next;
    }
    if (tag === "TEXTAREA") return;
  }
  morphChildren(from, to);
}

function morphChildren(from, to) {
  const fromKids = Array.from(from.childNodes);
  const toKids = Array.from(to.childNodes);
  const keyed = new Map();
  fromKids.forEach((n) => { if (n.nodeType === 1 && n.getAttribute("data-key")) keyed.set(n.getAttribute("data-key"), n); });
  let cursor = from.firstChild;
  for (const target of toKids) {
    let match = null;
    const key = target.nodeType === 1 ? target.getAttribute("data-key") : null;
    if (key && keyed.has(key)) {
      match = keyed.get(key);
      keyed.delete(key);
    } else if (cursor && !(cursor.nodeType === 1 && cursor.getAttribute("data-key") && !key) && sameNode(cursor, target)) {
      match = cursor;
    }
    if (match) {
      if (match !== cursor) from.insertBefore(match, cursor);
      else cursor = cursor.nextSibling;
      morphNode(match, target);
    } else {
      from.insertBefore(target.cloneNode(true), cursor);
    }
  }
  while (cursor) {
    const next = cursor.nextSibling;
    from.removeChild(cursor);
    cursor = next;
  }
}

/** Replace the children of `el` with `markup`, reusing existing DOM where possible. */
export function morph(el, markup) {
  const tpl = document.createElement("template");
  tpl.innerHTML = String(markup);
  const wrapper = document.createElement(el.tagName);
  wrapper.appendChild(tpl.content);
  morphChildren(el, wrapper);
}

// ── Form helpers ────────────────────────────────────────────────────────────
/** Serialize a form: supports name="a.b" nesting, data-type="number|bool|list|json", checkboxes. */
export function formData(form) {
  const out = {};
  const set = (path, value) => {
    const parts = path.split(".");
    let obj = out;
    parts.slice(0, -1).forEach((p) => { obj = obj[p] ??= {}; });
    obj[parts.at(-1)] = value;
  };
  for (const el of form.querySelectorAll("[name]")) {
    if (el.disabled) continue;
    const name = el.name;
    const type = el.dataset.type;
    let value;
    if (el.type === "checkbox") {
      if (el.dataset.group) {
        const arr = name.split(".").reduce((o, p) => (o ? o[p] : undefined), out) || [];
        if (el.checked) arr.push(el.value);
        set(name, arr);
        continue;
      }
      value = el.checked;
    } else if (el.type === "radio") {
      if (!el.checked) continue;
      value = el.value;
    } else {
      value = el.value;
    }
    if (type === "number") value = value === "" ? null : Number(value);
    else if (type === "bool") value = value === "" ? null : value === "true" || value === true;
    else if (type === "list") value = String(value).split(/[\n,]/).map((s) => s.trim()).filter(Boolean);
    else if (type === "lines") value = String(value).split("\n").map((s) => s.trim()).filter(Boolean);
    else if (type === "json") { try { value = JSON.parse(value || "null"); } catch { value = null; } }
    else if (type === "nullable") value = value === "" ? null : value;
    set(name, value);
  }
  return out;
}

// ── Views ───────────────────────────────────────────────────────────────────
/**
 * Mount a view into a container. Returns the live view object with:
 *   view.state, view.set(patch), view.update(), view.el, view.destroy()
 */
export function mountView(container, view) {
  view.state = view.state || {};
  view.el = container;
  let scheduled = false;
  let destroyed = false;
  const inputTimers = new WeakMap();

  view.update = () => {
    if (destroyed || scheduled) return;
    scheduled = true;
    queueMicrotask(() => {
      scheduled = false;
      if (destroyed) return;
      try {
        morph(container, view.render(view.state, view));
        view.afterRender?.(view);
      } catch (err) {
        console.error("Render error", err);
        container.innerHTML = `<div class="panel error-panel"><h3>Something broke while rendering this view.</h3><pre>${escapeHtml(err?.stack || err)}</pre></div>`;
      }
    });
  };
  view.set = (patch) => {
    Object.assign(view.state, typeof patch === "function" ? patch(view.state) : patch);
    view.update();
  };

  const call = (name, ...args) => {
    const fn = view.actions?.[name];
    if (!fn) { console.warn(`No action "${name}"`); return; }
    try {
      const r = fn(...args, view);
      if (r && typeof r.catch === "function") r.catch((err) => view.onError ? view.onError(err) : console.error(err));
    } catch (err) {
      view.onError ? view.onError(err) : console.error(err);
    }
  };

  const onClick = (e) => {
    const el = e.target.closest("[data-action]");
    if (!el || !container.contains(el)) return;
    if (el.tagName === "A" && !el.dataset.prevent && el.getAttribute("href")?.startsWith("http")) return;
    e.preventDefault();
    if (el.hasAttribute("disabled") || el.getAttribute("aria-disabled") === "true") return;
    call(el.dataset.action, e, el);
  };
  const onSubmit = (e) => {
    const form = e.target.closest("form[data-submit]");
    if (!form || !container.contains(form)) return;
    e.preventDefault();
    call(form.dataset.submit, e, form, formData(form));
  };
  const onChange = (e) => {
    const el = e.target.closest("[data-change]");
    if (!el || !container.contains(el)) return;
    call(el.dataset.change, e, el);
  };
  const onInput = (e) => {
    const el = e.target.closest("[data-input]");
    if (!el || !container.contains(el)) return;
    clearTimeout(inputTimers.get(el));
    inputTimers.set(el, setTimeout(() => call(el.dataset.input, e, el), Number(el.dataset.debounce ?? 250)));
  };
  container.addEventListener("click", onClick);
  container.addEventListener("submit", onSubmit);
  container.addEventListener("change", onChange);
  container.addEventListener("input", onInput);

  view.destroy = () => {
    destroyed = true;
    container.removeEventListener("click", onClick);
    container.removeEventListener("submit", onSubmit);
    container.removeEventListener("change", onChange);
    container.removeEventListener("input", onInput);
    view.onDestroy?.(view);
  };

  container.innerHTML = String(view.render(view.state, view));
  view.afterRender?.(view);
  Promise.resolve(view.init?.(view)).catch((err) => (view.onError ? view.onError(err) : console.error(err)));
  return view;
}
