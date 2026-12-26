// Global app store: session user, meta, unread counts. Tiny pub/sub.

const state = {
  user: null,
  meta: null,
  unread: 0,
  theme: localStorage.getItem("cb-theme") || "dark",
  sidebarCollapsed: localStorage.getItem("cb-sidebar") === "1",
};
const subs = new Set();

export const store = {
  get: () => state,
  set(patch) {
    Object.assign(state, patch);
    subs.forEach((fn) => fn(state));
  },
  subscribe(fn) { subs.add(fn); return () => subs.delete(fn); },
};

export function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem("cb-theme", theme);
  store.set({ theme });
}

export const isAdmin = () => state.user?.role === "admin";
