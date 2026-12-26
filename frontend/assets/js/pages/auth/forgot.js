// Forgot password request page (/forgot-password).
import { api } from "../../lib/api.js";
import { html } from "../../lib/dom.js";
import { store } from "../../lib/store.js";
import { icon } from "../../components/icons.js";
import { callout, errorCallout, withBusy } from "../_kit.js";
import { authFrame } from "./login.js";

export default function forgot() {
  const emailEnabled = store.get().meta?.email_enabled;
  return {
    state: { email: "", sent: false, message: "", error: null },
    render(s) {
      return authFrame(html`
        <div>
          <div class="designation">AUTH-03 · RECOVERY</div>
          <h1 style="margin-top:8px">Reset your password</h1>
          <p class="muted small" style="margin-top:6px">Enter the email associated with your account and we'll issue a single-use reset link valid for 2 hours.</p>
        </div>
        ${emailEnabled === false ? callout("Outbound email is not configured on this server. Ask your deployment administrator if you cannot receive reset links.", "warning", "info") : ""}
        ${s.sent
          ? html`
            <div class="stack">
              <div class="auth-status-icon ok">${icon("mail", { size: 24 })}</div>
              <p class="text-2">${s.message || "If an account exists for that email, a reset link has been sent."}</p>
              <a class="btn btn-secondary btn-block" href="/login">Return to sign in</a>
            </div>`
          : html`
            ${errorCallout(s.error)}
            <form data-submit="submit" class="stack" novalidate>
              <label class="field">
                <span class="field-label">Email address<i class="req">*</i></span>
                <input type="email" name="email" autocomplete="email" required value="${s.email}" placeholder="you@domain.com" />
              </label>
              <button type="submit" class="btn btn-primary btn-lg btn-block">Send reset link</button>
            </form>
            <p class="auth-foot"><a class="link" href="/login">Back to sign in</a></p>`}
      `);
    },
    actions: {
      async submit(e, form, data, view) {
        const email = String(data.email || "").trim();
        view.set({ email, error: null });
        if (!email) {
          view.set({ error: { message: "Enter your email address." } });
          return;
        }
        const btn = form.querySelector("button[type=submit]");
        try {
          const res = await withBusy(btn, () => api.post("/auth/forgot-password", { email }));
          view.set({ sent: true, message: res?.message || "" });
        } catch (err) {
          view.set({ error: err });
        }
      },
    },
  };
}
