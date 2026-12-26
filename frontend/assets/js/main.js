// CareerBunker SPA entry point: session bootstrap, routes, layouts, page mounting.
import { api, auth, refreshSession } from "./lib/api.js";
import { escapeHtml, morph, mountView } from "./lib/dom.js";
import { navigate, onRouteChange, route, setNotFound, startRouter } from "./lib/router.js";
import { applyTheme, store } from "./lib/store.js";
import { toast } from "./lib/ui.js";
import { sidebar, topbar } from "./components/shell.js";

// ── Routes ──────────────────────────────────────────────────────────────────
// layout: "public" (marketing) · "auth" (centered card) · "app" (dashboard shell) · "bare"
const P = (name) => () => import(`./pages/${name}.js`);

route("/", P("landing"), { layout: "public", title: "Your Career Command Center", publicOnly: false });
route("/pricing", P("landing"), { layout: "public", title: "Pricing", section: "pricing" });
route("/legal/:doc", P("legal"), { layout: "public", title: "Legal" });
route("/login", P("auth/login"), { layout: "auth", title: "Sign in", guestOnly: true });
route("/register", P("auth/register"), { layout: "auth", title: "Create account", guestOnly: true });
route("/forgot-password", P("auth/forgot"), { layout: "auth", title: "Reset password" });
route("/reset-password", P("auth/reset"), { layout: "auth", title: "Choose a new password" });
route("/verify-email", P("auth/verify"), { layout: "auth", title: "Verify email" });
route("/onboarding", P("onboarding"), { layout: "bare", title: "Set up your bunker", auth: true });

route("/app", P("app/overview"), { layout: "app", title: "Overview", auth: true });
route("/app/discovery", P("app/jobs"), { layout: "app", title: "Job Discovery", auth: true, view: "discovery" });
route("/app/recommended", P("app/jobs"), { layout: "app", title: "Recommended Jobs", auth: true, view: "recommended" });
route("/app/saved", P("app/jobs"), { layout: "app", title: "Saved Jobs", auth: true, view: "saved" });
route("/app/jobs/:id", P("app/job-detail"), { layout: "app", title: "Job", auth: true });
route("/app/profile", P("app/profile"), { layout: "app", title: "Candidate Profile", auth: true });
route("/app/preferences", P("app/preferences"), { layout: "app", title: "Job Preferences", auth: true });
route("/app/answers", P("app/answers"), { layout: "app", title: "Answer Library", auth: true });
route("/app/resumes", P("app/resumes"), { layout: "app", title: "Resume Builder", auth: true });
route("/app/resumes/:id", P("app/resume-editor"), { layout: "app", title: "Resume Editor", auth: true });
route("/app/cover-letters", P("app/cover-letters"), { layout: "app", title: "Cover Letters", auth: true });
route("/app/cover-letters/:id", P("app/cover-letter-editor"), { layout: "app", title: "Cover Letter", auth: true });
route("/app/queue", P("app/queue"), { layout: "app", title: "Application Queue", auth: true });
route("/app/tracker", P("app/tracker"), { layout: "app", title: "Application Tracker", auth: true });
route("/app/applications/:id", P("app/application-detail"), { layout: "app", title: "Application", auth: true });
route("/app/interviews", P("app/interviews"), { layout: "app", title: "Interviews & Offers", auth: true });
route("/app/connections", P("app/connections"), { layout: "app", title: "Platform Connections", auth: true });
route("/app/automation", P("app/automation"), { layout: "app", title: "Automation", auth: true });
route("/app/notifications", P("app/notifications"), { layout: "app", title: "Notifications", auth: true });
route("/app/activity", P("app/activity"), { layout: "app", title: "Activity Logs", auth: true });
route("/app/settings", P("app/settings"), { layout: "app", title: "Account Settings", auth: true });

route("/admin", P("admin/overview"), { layout: "app", title: "Admin Overview", auth: true, admin: true });
route("/admin/users", P("admin/users"), { layout: "app", title: "Users", auth: true, admin: true });
route("/admin/system", P("admin/system"), { layout: "app", title: "Workers & Queue", auth: true, admin: true });
route("/admin/sources", P("admin/sources"), { layout: "app", title: "Job Sources", auth: true, admin: true });
route("/admin/activity", P("admin/activity"), { layout: "app", title: "Audit Log", auth: true, admin: true });
route("/admin/settings", P("admin/settings"), { layout: "app", title: "Platform Settings", auth: true, admin: true });
setNotFound(P("not-found"));

// ── Session ─────────────────────────────────────────────────────────────────
async function restoreSession() {
  try {
    const data = await refreshSession();
    store.set({ user: data.user });
  } catch {
    store.set({ user: null });
  }
}

export async function signIn(data) {
  auth.set(data.access_token);
  store.set({ user: data.user });
  pollCounts();
}

export async function signOut() {
  try { await api.post("/auth/logout"); } catch { /* ignore */ }
  auth.clear();
  store.set({ user: null, unread: 0 });
  navigate("/login", { replace: true });
}

auth.onLogout(() => {
  if (store.get().user) {
    store.set({ user: null });
    toast("Your session ended. Please sign in again.", "warning");
    navigate(`/login?next=${encodeURIComponent(location.pathname + location.search)}`, { replace: true });
  }
});

// Unread notifications, queue size and automation status for the chrome.
let countsTimer = null;
async function pollCounts() {
  clearTimeout(countsTimer);
  if (!store.get().user) return;
  try {
    const [n, a] = await Promise.all([api.get("/notifications/unread-count"), api.get("/automation/status")]);
    store.set({ unread: n.count ?? 0, automation: a, queueCount: a.queue_pending ?? 0 });
    renderChrome();
  } catch { /* transient */ }
  countsTimer = setTimeout(pollCounts, document.hidden ? 120000 : 45000);
}
export const refreshCounts = pollCounts;

// ── Layout & mounting ───────────────────────────────────────────────────────
const root = document.getElementById("app");
let currentView = null;
let currentLayout = null;

function ensureLayout(layout) {
  if (currentLayout === layout) return;
  currentLayout = layout;
  document.body.dataset.layout = layout;
  if (layout === "app") {
    root.innerHTML = `<div class="shell"><div id="sidebar-slot"></div><div class="shell-main"><div id="topbar-slot"></div><main id="page" class="page" tabindex="-1"></main></div></div><div class="sidebar-scrim" data-shell="scrim"></div>`;
  } else if (layout === "auth") {
    root.innerHTML = `<main id="page" class="auth-layout"></main>`;
  } else {
    root.innerHTML = `<main id="page" class="${layout}-layout"></main>`;
  }
}

function renderChrome() {
  if (currentLayout !== "app") return;
  const s = store.get();
  const path = location.pathname;
  const sb = document.getElementById("sidebar-slot");
  const tb = document.getElementById("topbar-slot");
  if (sb) morph(sb, sidebar({ path, user: s.user, badges: { unread: s.unread, queue: s.queueCount }, collapsed: s.sidebarCollapsed }));
  if (tb) morph(tb, topbar({ user: s.user, unread: s.unread, automation: s.automation, theme: s.theme }));
  document.querySelector(".shell")?.classList.toggle("sidebar-collapsed", !!s.sidebarCollapsed);
}

async function render(current) {
  const { meta = {}, loader, params, query } = current;
  const user = store.get().user;
  if (meta.auth && !user) return navigate(`/login?next=${encodeURIComponent(location.pathname + location.search)}`, { replace: true });
  if (meta.guestOnly && user) return navigate(query.next || "/app", { replace: true });
  if (meta.admin && user?.role !== "admin") return navigate("/app", { replace: true });
  if (meta.layout === "app" && user && !user.onboarding_completed && !sessionStorage.getItem("cb-skip-onboarding")) {
    return navigate("/onboarding", { replace: true });
  }

  document.title = `${meta.title || "CareerBunker"} · CareerBunker`;
  currentView?.destroy?.();
  currentView = null;
  ensureLayout(meta.layout || "public");
  document.body.classList.remove("nav-open");
  renderChrome();
  const page = document.getElementById("page");
  page.innerHTML = `<div class="loading-block"><span class="scanline"></span></div>`;
  try {
    const mod = await loader();
    if (current !== currentRouteToken) return; // navigated away while loading
    const factory = mod.default;
    const view = factory({ params, query, meta, user: store.get().user, navigate });
    currentView = mountView(page, view);
    if (meta.layout === "app") page.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  } catch (err) {
    console.error(err);
    page.innerHTML = `<div class="empty-state error"><h3>Failed to load this page</h3><p>${escapeHtml(err.message || err)}</p></div>`;
  }
}

let currentRouteToken = null;
onRouteChange((current) => { currentRouteToken = current; render(current); });

// Shell interactions (delegated at document level; pages use their own views).
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-shell]");
  const menu = document.querySelector(".user-menu .menu");
  if (menu && !e.target.closest(".user-menu")) menu.hidden = true;
  if (!el) return;
  const action = el.dataset.shell;
  if (action === "theme") { applyTheme(store.get().theme === "dark" ? "light" : "dark"); renderChrome(); }
  else if (action === "collapse") { const c = !store.get().sidebarCollapsed; localStorage.setItem("cb-sidebar", c ? "1" : "0"); store.set({ sidebarCollapsed: c }); renderChrome(); }
  else if (action === "usermenu") { if (menu) menu.hidden = !menu.hidden; }
  else if (action === "logout") signOut();
  else if (action === "menu") document.body.classList.add("nav-open");
  else if (action === "scrim") document.body.classList.remove("nav-open");
});
document.addEventListener("submit", (e) => {
  const form = e.target.closest("[data-shell-submit=search]");
  if (!form) return;
  e.preventDefault();
  const q = new FormData(form).get("q")?.toString().trim();
  navigate(`/app/discovery${q ? `?q=${encodeURIComponent(q)}` : ""}`);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) {
    const input = document.querySelector(".global-search input");
    if (input) { e.preventDefault(); input.focus(); }
  }
});
document.addEventListener("visibilitychange", () => { if (!document.hidden) pollCounts(); });

// ── Boot ────────────────────────────────────────────────────────────────────
(async function boot() {
  applyTheme(store.get().theme);
  try { store.set({ meta: await api.get("/meta") }); } catch { /* meta optional */ }
  await restoreSession();
  startRouter();
  pollCounts();
})();
