// Application shell: sidebar navigation, top command bar, layout switching.
import { cx, html } from "../lib/dom.js";
import { initials } from "../lib/format.js";
import { icon, logoMark } from "./icons.js";

export const NAV = [
  { group: "Command", items: [{ path: "/app", label: "Overview", icon: "overview", exact: true }] },
  {
    group: "Discovery",
    items: [
      { path: "/app/discovery", label: "Job Discovery", icon: "radar" },
      { path: "/app/recommended", label: "Recommended", icon: "target" },
      { path: "/app/saved", label: "Saved Jobs", icon: "bookmark" },
    ],
  },
  {
    group: "Dossier",
    items: [
      { path: "/app/profile", label: "Candidate Profile", icon: "user" },
      { path: "/app/preferences", label: "Job Preferences", icon: "sliders" },
      { path: "/app/answers", label: "Answer Library", icon: "library" },
      { path: "/app/resumes", label: "Resume Builder", icon: "file" },
      { path: "/app/cover-letters", label: "Cover Letters", icon: "mail" },
    ],
  },
  {
    group: "Operations",
    items: [
      { path: "/app/queue", label: "Application Queue", icon: "queue", badgeKey: "queue" },
      { path: "/app/tracker", label: "Application Tracker", icon: "kanban" },
      { path: "/app/interviews", label: "Interviews & Offers", icon: "handshake" },
    ],
  },
  {
    group: "Systems",
    items: [
      { path: "/app/connections", label: "Platform Connections", icon: "plug" },
      { path: "/app/automation", label: "Automation", icon: "cpu" },
      { path: "/app/notifications", label: "Notifications", icon: "bell", badgeKey: "unread" },
      { path: "/app/activity", label: "Activity Logs", icon: "log" },
    ],
  },
];

export const ADMIN_NAV = {
  group: "Administration",
  items: [
    { path: "/admin", label: "Admin Overview", icon: "shield", exact: true },
    { path: "/admin/users", label: "Users", icon: "users" },
    { path: "/admin/system", label: "Workers & Queue", icon: "server" },
    { path: "/admin/sources", label: "Job Sources", icon: "database" },
    { path: "/admin/activity", label: "Audit Log", icon: "log" },
    { path: "/admin/settings", label: "Platform Settings", icon: "settings" },
  ],
};

function isActive(item, path) {
  return item.exact ? path === item.path || path === `${item.path}/` : path === item.path || path.startsWith(`${item.path}/`);
}

export function sidebar({ path, user, badges = {}, collapsed = false }) {
  const groups = user?.role === "admin" ? [...NAV, ADMIN_NAV] : NAV;
  return html`<aside class="${cx("sidebar", collapsed && "collapsed")}" aria-label="Main navigation">
    <a class="brand" href="/app" aria-label="CareerBunker home">
      ${logoMark(26)}
      <span class="brand-text"><span class="wordmark">CAREER<b>BUNKER</b></span><span class="brand-tag">Command Center</span></span>
    </a>
    <nav class="nav">
      ${groups.map((g) => html`<div class="nav-group">
        <div class="nav-group-label">${g.group}</div>
        ${g.items.map((it) => {
          const count = it.badgeKey ? badges[it.badgeKey] : 0;
          return html`<a href="${it.path}" class="${cx("nav-item", isActive(it, path) && "active")}" title="${it.label}">
            ${icon(it.icon, { size: 17 })}<span class="nav-label">${it.label}</span>${count ? html`<span class="nav-badge">${count > 99 ? "99+" : count}</span>` : ""}
          </a>`;
        })}
      </div>`)}
    </nav>
    <div class="sidebar-foot">
      <a href="/app/settings" class="${cx("nav-item", path.startsWith("/app/settings") && "active")}" title="Account settings">${icon("settings", { size: 17 })}<span class="nav-label">Account</span></a>
      <button class="nav-item collapse-btn" data-shell="collapse" title="Collapse sidebar">${icon(collapsed ? "chevronRight" : "chevronLeft", { size: 17 })}<span class="nav-label">Collapse</span></button>
    </div>
  </aside>`;
}

export function topbar({ user, unread = 0, automation = null, theme = "dark" }) {
  const auto = automation || {};
  const state = auto.paused ? "paused" : auto.discovery_enabled === false ? "off" : "active";
  const stateLabel = { active: "Autopilot active", paused: "Autopilot paused", off: "Autopilot off" }[state];
  return html`<header class="topbar">
    <button class="icon-btn mobile-only" data-shell="menu" aria-label="Open navigation">${icon("menu")}</button>
    <form class="global-search" data-shell-submit="search" role="search">
      ${icon("search", { size: 16 })}
      <input name="q" placeholder="Search discovered jobs, companies, skills…" autocomplete="off" aria-label="Search jobs" />
      <kbd>/</kbd>
    </form>
    <div class="topbar-right">
      <a href="/app/automation" class="${cx("autopilot", `autopilot-${state}`)}" title="${auto.next_discovery_at ? `Next scan ${new Date(auto.next_discovery_at).toLocaleTimeString()}` : stateLabel}">
        <i class="pulse"></i><span class="autopilot-text">${stateLabel}</span>
      </a>
      <button class="icon-btn" data-shell="theme" aria-label="Toggle theme" title="Toggle theme">${icon(theme === "dark" ? "sun" : "moon")}</button>
      <a href="/app/notifications" class="icon-btn bell" aria-label="Notifications">${icon("bell")}${unread ? html`<span class="bell-count">${unread > 99 ? "99+" : unread}</span>` : ""}</a>
      <div class="user-menu">
        <button class="user-btn" data-shell="usermenu" aria-haspopup="true">
          <span class="avatar">${initials(user?.full_name || user?.email)}</span>
          <span class="user-meta"><span class="user-name">${user?.full_name || user?.email || ""}</span><span class="user-plan">${user?.plan_name || ""} plan${user?.role === "admin" ? " · Admin" : ""}</span></span>
          ${icon("chevronDown", { size: 14 })}
        </button>
        <div class="menu" hidden>
          <a href="/app/settings" class="menu-item">${icon("settings", { size: 16 })} Account settings</a>
          <a href="/app/profile" class="menu-item">${icon("user", { size: 16 })} Candidate profile</a>
          ${user?.role === "admin" ? html`<a href="/admin" class="menu-item">${icon("shield", { size: 16 })} Admin console</a>` : ""}
          <hr />
          <button class="menu-item" data-shell="logout">${icon("logout", { size: 16 })} Sign out</button>
        </div>
      </div>
    </div>
  </header>`;
}
