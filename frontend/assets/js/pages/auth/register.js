// Account registration page (/register).
import { api } from "../../lib/api.js";
import { html } from "../../lib/dom.js";
import { store } from "../../lib/store.js";
import { signIn } from "../../main.js";
import { icon } from "../../components/icons.js";
import { callout, errorCallout, passwordActions, passwordField, passwordStrength, withBusy } from "../_kit.js";
import { authFrame } from "./login.js";

export default function register({ navigate }) {
  const regOpen = store.get().meta?.registration_open !== false;
  return {
    state: { full_name: "", email: "", error: null, regOpen },
    render(s) {
      return authFrame(html`
        <div>
          <div class="designation">AUTH-02 · REGISTER</div>
          <h1 style="margin-top:8px">Create your account</h1>
          <p class="muted small" style="margin-top:6px">Provision your private dossier, job radar, and application pipeline.</p>
        </div>
        ${!s.regOpen ? callout("Registration is currently closed on this deployment. If you are deploying a fresh instance, the first account can still be created.", "warning", "alert") : ""}
        ${errorCallout(s.error)}
        <form data-submit="submit" class="stack" novalidate>
          <label class="field">
            <span class="field-label">Full name</span>
            <input type="text" name="full_name" autocomplete="name" value="${s.full_name}" placeholder="Your name" />
          </label>
          <label class="field">
            <span class="field-label">Email address<i class="req">*</i></span>
            <input type="email" name="email" autocomplete="email" required value="${s.email}" placeholder="you@domain.com" />
          </label>
          ${passwordField({ label: "Password", name: "password", autocomplete: "new-password", required: true, meter: true })}
          <p class="tiny muted" style="margin:0">By creating an account you agree to our <a class="link" href="/legal/terms">Terms</a>, <a class="link" href="/legal/privacy">Privacy Policy</a>, and <a class="link" href="/legal/acceptable-use">Acceptable Use Policy</a>.</p>
          <button type="submit" class="btn btn-primary btn-lg btn-block">Create account ${icon("arrowRight", { size: 16 })}</button>
        </form>
        <p class="auth-foot">Already have an account? <a class="link" href="/login">Sign in</a></p>
      `);
    },
    actions: {
      ...passwordActions,
      async submit(e, form, data, view) {
        const full_name = String(data.full_name || "").trim();
        const email = String(data.email || "").trim();
        const password = String(data.password || "");
        view.set({ full_name, email, error: null });
        if (!email) {
          view.set({ error: { message: "Enter a valid email address." } });
          return;
        }
        if (!passwordStrength(password).ok) {
          view.set({ error: { message: "Choose a stronger password (10+ characters and at least 3 of: lowercase, uppercase, digit, symbol)." } });
          return;
        }
        const btn = form.querySelector("button[type=submit]");
        try {
          const res = await withBusy(btn, () => api.post("/auth/register", { full_name, email, password }));
          await signIn(res);
          navigate("/onboarding", { replace: true });
        } catch (err) {
          view.set({ error: err });
        }
      },
    },
  };
}
