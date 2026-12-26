// Email verification page (/verify-email?token=...).
import { api } from "../../lib/api.js";
import { html } from "../../lib/dom.js";
import { store } from "../../lib/store.js";
import { icon } from "../../components/icons.js";
import { errorCallout } from "../_kit.js";
import { authFrame } from "./login.js";

export default function verify({ query, user }) {
  const token = String(query?.token || "");
  return {
    state: { status: token ? "loading" : "missing", error: null },
    async init(view) {
      if (!token) return;
      try {
        await api.post("/auth/verify-email", { token });
        const cur = store.get().user;
        if (cur) store.set({ user: { ...cur, email_verified: true } });
        view.set({ status: "ok", error: null });
      } catch (err) {
        view.set({ status: "error", error: err });
      }
    },
    render(s) {
      const target = user ? "/app" : "/login";
      const targetLabel = user ? "Open dashboard" : "Sign in";
      return authFrame(html`
        <div>
          <div class="designation">AUTH-05 · VERIFICATION</div>
          <h1 style="margin-top:8px">Email verification</h1>
        </div>
        ${s.status === "loading"
          ? html`<div class="loading-block" style="padding:28px 0"><span class="scanline"></span><span class="mono muted">VERIFYING TOKEN…</span></div>`
          : s.status === "ok"
            ? html`
              <div class="stack">
                <div class="auth-status-icon ok">${icon("checkCircle", { size: 24 })}</div>
                <p class="text-2">Your email address is verified. Notifications and account recovery are now active.</p>
                <a class="btn btn-primary btn-block" href="${target}">${targetLabel} ${icon("arrowRight", { size: 15 })}</a>
              </div>`
            : s.status === "missing"
              ? html`
                <div class="stack">
                  <div class="auth-status-icon err">${icon("alert", { size: 24 })}</div>
                  <p class="text-2">No verification token was found in this link. Open the full link from your email or request a new one from Account Settings.</p>
                  <a class="btn btn-secondary btn-block" href="${target}">${targetLabel}</a>
                </div>`
              : html`
                <div class="stack">
                  <div class="auth-status-icon err">${icon("alert", { size: 24 })}</div>
                  ${errorCallout(s.error)}
                  <a class="btn btn-secondary btn-block" href="${user ? "/app/settings" : "/login"}">${user ? "Go to account settings" : "Sign in"}</a>
                </div>`}
      `);
    },
  };
}
