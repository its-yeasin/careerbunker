// Sign-in page (/login) + shared auth layout chrome for sibling auth views.
import { api } from "../../lib/api.js";
import { html } from "../../lib/dom.js";
import { signIn } from "../../main.js";
import { icon, logoMark } from "../../components/icons.js";
import { errorCallout, passwordActions, passwordField, withBusy } from "../_kit.js";

export function authFrame(card) {
  return html`
    <aside class="auth-aside" aria-label="CareerBunker overview">
      <a href="/" class="auth-aside-brand">
        ${logoMark(28)}
        <span class="brand-text"><span class="wordmark">CAREER<b>BUNKER</b></span><span class="brand-tag">Command Center</span></span>
      </a>
      <div class="auth-aside-body">
        <div class="designation" style="color:#8B8676">OPERATIONS ACCESS</div>
        <h2>24/7 job scouting. <em>Human-approved</em> dispatch.</h2>
        <p>Every discovered lead is scored transparently against your structured dossier. Imported facts and AI drafts remain flagged unverified until you explicitly confirm them.</p>
        <ul class="auth-checklist">
          <li>${icon("check", { size: 15 })}<span>18 compliant sources including public APIs, ATS boards, RSS feeds, and IMAP alerts</span></li>
          <li>${icon("check", { size: 15 })}<span>Fact-grounded resume tailoring with bunker, classic, and compact ATS templates</span></li>
          <li>${icon("check", { size: 15 })}<span>Fernet-encrypted credentials and rotating httpOnly refresh sessions</span></li>
        </ul>
        <div class="auth-telemetry">
          <div><span>Sources</span><b>18</b></div>
          <div><span>Match Axes</span><b>6</b></div>
          <div><span>Gate Policy</span><b>Strict</b></div>
        </div>
      </div>
      <div class="auth-aside-foot">
        <a href="/legal/terms">Terms</a>
        <a href="/legal/privacy">Privacy</a>
        <a href="/legal/acceptable-use">Acceptable Use</a>
      </div>
    </aside>
    <section class="auth-main">
      <div class="auth-card">
        <a href="/" class="auth-mobile-brand pub-brand">
          ${logoMark(24)}
          <span class="brand-text"><span class="wordmark">CAREER<b>BUNKER</b></span><span class="brand-tag">Command Center</span></span>
        </a>
        ${card}
      </div>
    </section>`;
}

export default function login({ query, navigate }) {
  return {
    state: { email: "", error: null },
    render(s) {
      return authFrame(html`
        <div>
          <div class="designation">AUTH-01 · SIGN IN</div>
          <h1 style="margin-top:8px">Enter your bunker</h1>
          <p class="muted small" style="margin-top:6px">Sign in with your CareerBunker account to access discovery, dossier, and pipeline operations.</p>
        </div>
        ${errorCallout(s.error)}
        <form data-submit="submit" class="stack" novalidate>
          <label class="field">
            <span class="field-label">Email address<i class="req">*</i></span>
            <input type="email" name="email" autocomplete="email" required value="${s.email}" placeholder="you@domain.com" />
          </label>
          ${passwordField({ label: "Password", name: "password", autocomplete: "current-password", required: true })}
          <div class="auth-form-row">
            <span class="muted tiny mono">Session rotates automatically</span>
            <a class="link small" href="/forgot-password">Forgot password?</a>
          </div>
          <button type="submit" class="btn btn-primary btn-lg btn-block">Sign in ${icon("arrowRight", { size: 16 })}</button>
        </form>
        <p class="auth-foot">New to CareerBunker? <a class="link" href="/register">Create an account</a></p>
      `);
    },
    actions: {
      ...passwordActions,
      async submit(e, form, data, view) {
        const email = String(data.email || "").trim();
        const password = String(data.password || "");
        view.set({ email, error: null });
        if (!email || !password) {
          view.set({ error: { message: "Enter both your email address and password." } });
          return;
        }
        const btn = form.querySelector("button[type=submit]");
        try {
          const res = await withBusy(btn, () => api.post("/auth/login", { email, password }));
          await signIn(res);
          const next = query?.next && String(query.next).startsWith("/") && !String(query.next).startsWith("//") ? query.next : "/app";
          navigate(next, { replace: true });
        } catch (err) {
          view.set({ error: err });
        }
      },
    },
  };
}
