// API client: in-memory access token, silent refresh via httpOnly cookie,
// normalized errors, uploads and authenticated downloads.

const BASE = "/api";
let accessToken = null;
let refreshing = null;
const listeners = new Set();

export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message || "Request failed");
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export const auth = {
  get token() { return accessToken; },
  set(token) { accessToken = token; },
  clear() { accessToken = null; listeners.forEach((fn) => fn(null)); },
  onLogout(fn) { listeners.add(fn); return () => listeners.delete(fn); },
};

export async function refreshSession() {
  if (!refreshing) {
    refreshing = fetch(`${BASE}/auth/refresh`, { method: "POST", credentials: "same-origin" })
      .then(async (r) => {
        if (!r.ok) throw new ApiError(r.status, "no_session", "Session expired");
        const data = await r.json();
        accessToken = data.access_token;
        return data;
      })
      .finally(() => { setTimeout(() => { refreshing = null; }, 0); });
  }
  return refreshing;
}

function buildUrl(path, params) {
  const url = new URL(BASE + path, window.location.origin);
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      if (v === undefined || v === null || v === "") continue;
      if (Array.isArray(v)) v.forEach((x) => url.searchParams.append(k, x));
      else url.searchParams.set(k, v);
    }
  }
  return url.pathname + url.search;
}

async function parseError(res) {
  let body = null;
  try { body = await res.json(); } catch { /* not json */ }
  const err = body?.error || {};
  const fallback = res.status >= 500 ? "The server hit an error. Please try again." : `Request failed (${res.status})`;
  return new ApiError(res.status, err.code || "http_error", err.message || body?.detail || fallback, err.details);
}

export async function request(method, path, { body, params, form, retry = true, raw = false } = {}) {
  const headers = {};
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  let res;
  try {
    res = await fetch(buildUrl(path, params), { method, headers, body: payload, credentials: "same-origin" });
  } catch {
    throw new ApiError(0, "network", "Can't reach the CareerBunker server. Check your connection.");
  }
  if (res.status === 401 && retry && !path.startsWith("/auth/login") && !path.startsWith("/auth/refresh")) {
    try {
      await refreshSession();
      return request(method, path, { body, params, form, retry: false, raw });
    } catch {
      auth.clear();
      throw await parseError(res);
    }
  }
  if (!res.ok) throw await parseError(res);
  if (raw) return res;
  if (res.status === 204) return null;
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res.text();
}

export const api = {
  get: (path, params) => request("GET", path, { params }),
  post: (path, body, params) => request("POST", path, { body: body ?? {}, params }),
  put: (path, body) => request("PUT", path, { body: body ?? {} }),
  patch: (path, body) => request("PATCH", path, { body: body ?? {} }),
  del: (path, body) => request("DELETE", path, body ? { body } : {}),
  upload: (path, file, fields = {}) => {
    const fd = new FormData();
    fd.append("file", file);
    Object.entries(fields).forEach(([k, v]) => fd.append(k, v));
    return request("POST", path, { form: fd });
  },
  /** Download an authenticated file and trigger the browser save dialog. */
  download: async (path, params, fallbackName = "download") => {
    const res = await request("GET", path, { params, raw: true });
    const blob = await res.blob();
    const cd = res.headers.get("content-disposition") || "";
    const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    const name = m ? decodeURIComponent(m[1]) : fallbackName;
    const url = URL.createObjectURL(blob);
    const a = Object.assign(document.createElement("a"), { href: url, download: name });
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  },
};
