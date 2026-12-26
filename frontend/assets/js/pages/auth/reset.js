// Reset password page (/reset-password?token=...).
import { api } from "../../lib/api.js";
import { html } from "../../lib/dom.js";
import { icon } from "../../components/icons.js";
import { callout, errorCallout, passwordActions, passwordField, passwordStrength, withBusy } from "../_kit.js";
import { authFrame } from "./login.js";

export default function reset({ query }) {
  const token = String(query?.token || "");
  return {
    state: { token, done: false, error: null },
    render(s) {
      return authFrame(html`
        <div>
          <div class="designation">AUTH-04 · CREDENTIAL RESET</div>
          <h1 style="margin-top:8px">Choose a new password</h1>
          <p class="muted small" style="margin-top:6px">Resetting your password revokes all active sessions across devices.</p>
        </div>
        ${!s.token
          ? html`
            ${callout("This reset link is missing a token. Request a new password reset link to continue.", "danger", "alert")}
            <a class="btn btn-secondary btn-block" href="/forgot-password">Request reset link</a>`
          : s.done
            ? html`
              <div class="stack">
                <div class="auth-status-icon ok">${icon("checkCircle", { size: 24 })}</div>
                <p class="text-2">Your password has been updated and all previous sessions have been revoked. Sign in with your new password.</p>
                <a class="btn btn-primary btn-block" href="/login">Sign in ${icon("arrowRight", { size: 15 })}</a>
              </div>`
            : html`
              ${errorCallout(s.error)}
              <form data-submit="submit" class="stack" novalidate>
                ${passwordField({ label: "New password", name: "password", autocomplete: "new-password", required: true, meter: true })}
                ${passwordField({ label: "Confirm new password", name: "confirm_password", autocomplete: "new-password", required: true })}
                <button type="submit" class="btn btn-primary btn-lg btn-block">Update password</button>
              </form>
              <p class="auth-foot"><a class="link" href="/login">Back to sign in</a></p>`}
      `);
    },
    actions: {
      ...passwordActions,
      async submit(e, form, data, view) {
        const password = String(data.password || "");
        const confirm = String(data.confirm_password || "");
        view.set({ error: null });
        if (!passwordStrength(password).ok) {
          view.set({ error: { message: "Password must be at least 10 characters and include 3 of: lowercase, uppercase, digit, symbol." } });
          return;
        }
        if (password !== confirm) {
          view.set({ error: { message: "Passwords do not match." } });
          return;
        }
        const btn = form.querySelector("button[type=submit]");
        try {
          await withBusy(btn, () => api.post("/auth/reset-password", { token: view.state.token, password }));
          view.set({ done: true });
        } catch (err) {
          view.set({ error: err });
        }
      },
    },
  };
}
