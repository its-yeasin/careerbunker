// History-API router with :params, guards and lazy page modules.

const routes = [];
let notFound = null;
let current = null;
const subscribers = new Set();

/** route("/app/jobs/:id", () => import("../pages/job.js"), { auth: true, title: "Job" }) */
export function route(pattern, loader, meta = {}) {
  const keys = [];
  const rx = new RegExp(
    "^" +
      pattern
        .replace(/\/$/, "")
        .replace(/[.+?^${}()|[\]\\]/g, "\\$&")
        .replace(/\\?\/:(\w+)/g, (_, k) => { keys.push(k); return "/([^/]+)"; })
        .replace(/\*/g, ".*") +
      "/?$",
  );
  routes.push({ pattern, rx, keys, loader, meta });
}

export const setNotFound = (loader) => { notFound = loader; };

export function match(pathname) {
  for (const r of routes) {
    const m = r.rx.exec(pathname);
    if (m) {
      const params = {};
      r.keys.forEach((k, i) => { params[k] = decodeURIComponent(m[i + 1]); });
      return { ...r, params };
    }
  }
  return null;
}

export function currentRoute() { return current; }

export function onRouteChange(fn) { subscribers.add(fn); return () => subscribers.delete(fn); }

export function navigate(to, { replace = false, state = null } = {}) {
  const url = new URL(to, window.location.origin);
  if (url.origin !== window.location.origin) { window.location.href = to; return; }
  const target = url.pathname + url.search + url.hash;
  if (target === window.location.pathname + window.location.search + window.location.hash && !replace) {
    resolve();
    return;
  }
  if (replace) history.replaceState(state, "", target);
  else history.pushState(state, "", target);
  resolve();
}

export function query() {
  return Object.fromEntries(new URLSearchParams(window.location.search));
}

/** Update query params without adding history noise. */
export function setQuery(patch, { replace = true } = {}) {
  const sp = new URLSearchParams(window.location.search);
  for (const [k, v] of Object.entries(patch)) {
    if (v === undefined || v === null || v === "" || v === false) sp.delete(k);
    else sp.set(k, v);
  }
  const qs = sp.toString();
  const url = window.location.pathname + (qs ? `?${qs}` : "");
  if (replace) history.replaceState(history.state, "", url);
  else history.pushState(history.state, "", url);
}

function resolve() {
  const m = match(window.location.pathname);
  current = m
    ? { ...m, path: window.location.pathname, query: query() }
    : { pattern: "*", loader: notFound, meta: {}, params: {}, path: window.location.pathname, query: query() };
  subscribers.forEach((fn) => fn(current));
}

export function startRouter() {
  window.addEventListener("popstate", resolve);
  document.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = e.target.closest("a[href]");
    if (!a || a.target || a.hasAttribute("download") || a.dataset.external !== undefined || a.dataset.action) return;
    const href = a.getAttribute("href");
    if (!href || href.startsWith("#") || href.startsWith("mailto:") || href.startsWith("tel:")) return;
    const url = new URL(href, window.location.origin);
    if (url.origin !== window.location.origin || url.pathname.startsWith("/api/")) return;
    e.preventDefault();
    navigate(url.pathname + url.search + url.hash);
  });
  resolve();
}
