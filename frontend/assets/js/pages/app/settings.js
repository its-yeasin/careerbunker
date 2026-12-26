// Account Settings — profile, password, email verification, sessions, plan, theme, export & account deletion.
import { api, auth } from "../../lib/api.js";
import { attr, cx, html } from "../../lib/dom.js";
import { fmtDateTime, timeAgo, titleCase } from "../../lib/format.js";
import { applyTheme, store } from "../../lib/store.js";
import { confirmDialog, notifyError, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import { badge, errorState, hazard, loading, pageHeader, panel } from "../../components/widgets.js";
import { signIn } from "../../main.js";
import { callout, validationText, withBusy } from "../_ops.js";

const TIMEZONES = [
  "UTC",
  "America/New_York",
  "America/Chicago",
  "America/Denver",
  "America/Los_Angeles",
  "America/Toronto",
  "America/Sao_Paulo",
  "Europe/London",
  "Europe/Berlin",
  "Europe/Paris",
  "Europe/Amsterdam",
  "Europe/Warsaw",
  "Asia/Dubai",
  "Asia/Karachi",
  "Asia/Dhaka",
  "Asia/Kolkata",
  "Asia/Bangkok",
  "Asia/Singapore",
  "Asia/Tokyo",
  "Australia/Sydney",
  "Pacific/Auckland",
];

function summarizeUA(ua) {
  if (!ua) return "Unknown device";
  const browser = /Edg\//i.test(ua) ? "Edge" : /Chrome\//i.test(ua) ? "Chrome" : /Firefox\//i.test(ua) ? "Firefox" : /Safari\//i.test(ua) ? "Safari" : "Client";
  const os = /Windows/i.test(ua) ? "Windows" : /Mac OS X/i.test(ua) ? "macOS" : /Android/i.test(ua) ? "Android" : /iPhone|iPad/i.test(ua) ? "iOS" : /Linux/i.test(ua) ? "Linux" : "";
  return os ? `${browser} on ${os}` : browser;
}

export default function settingsPage({ navigate }) {
  return {
    state: {
      loading: true,
      error: null,
      user: null,
      sessions: [],
      plans: [],
      theme: store.get().theme || "dark",
      savingAccount: false,
      savingPassword: false,
      pwError: "",
      exporting: false,
      deleting: false,
      delError: "",
    },

    init(view) {
      return this.load(view);
    },

    async load(view) {
      view.set({ loading: !view.state.user, error: null });
      try {
        const [meRes, sessRes, metaRes] = await Promise.all([
          api.get("/auth/me"),
          api.get("/auth/sessions"),
          api.get("/meta").catch(() => ({ plans: [] })),
        ]);
        const user = meRes?.user || meRes;
        store.set({ user });
        view.set({
          loading: false,
          user,
          sessions: sessRes?.items || [],
          plans: metaRes?.plans || store.get().meta?.plans || [],
          theme: store.get().theme || "dark",
        });
      } catch (err) {
        view.set({ loading: false, error: err });
      }
    },

    render(s) {
      if (s.loading) return loading("Loading account settings");
      if (s.error) return errorState(s.error);
      const u = s.user || {};
      const tzList = TIMEZONES.includes(u.timezone) ? TIMEZONES : [u.timezone || "UTC", ...TIMEZONES];
      const currentPlan = s.plans.find((p) => p.key === u.plan) || { key: u.plan || "free", name: titleCase(u.plan || "free"), limits: {} };

      return html`<div>
        ${pageHeader({
          code: "ACC-01 · ACCOUNT",
          title: "Account Settings",
          description: "Manage your identity, security sessions, plan limits, theme preference, data export, and account lifecycle.",
        })}

        <div class="settings-layout">
          <nav class="settings-nav" aria-label="Settings sections">
            <a href="#account">${icon("user", { size: 15 })} Account</a>
            <a href="#security">${icon("lock", { size: 15 })} Password &amp; Security</a>
            <a href="#sessions">${icon("server", { size: 15 })} Active Sessions</a>
            <a href="#plan">${icon("award", { size: 15 })} Plan &amp; Limits</a>
            <a href="#appearance">${icon("sun", { size: 15 })} Appearance</a>
            <a href="#export">${icon("download", { size: 15 })} Data Export</a>
            <a href="#danger" class="danger">${icon("alert", { size: 15 })} Danger Zone</a>
          </nav>

          <div class="stack-lg">
            <!-- Account -->
            <div id="account">
              ${panel({
                code: "IDENTITY",
                title: "Account & Timezone",
                body: html`<form data-submit="saveAccount" class="stack" novalidate>
                  <div class="form-grid">
                    <label class="field">
                      <span class="field-label">Full name</span>
                      <input name="full_name" value="${u.full_name || ""}" maxlength="160" required />
                    </label>
                    <label class="field">
                      <span class="field-label">Timezone</span>
                      <select name="timezone">
                        ${tzList.map((tz) => html`<option value="${tz}" ${attr("selected", tz === (u.timezone || "UTC"))}>${tz}</option>`)}
                      </select>
                      <span class="field-help">Used for daily digests, quiet hours, and scheduling.</span>
                    </label>
                    <label class="field full">
                      <span class="field-label">Email address</span>
                      <div class="row row-wrap">
                        <input value="${u.email || ""}" readonly disabled style="max-width:380px" />
                        ${u.email_verified
                          ? badge(html`${icon("checkCircle", { size: 12 })} Verified`, "success")
                          : html`${badge("Unverified", "warning")} <button type="button" class="btn btn-secondary btn-sm" data-action="resendVerification">${icon("mail", { size: 13 })} Resend verification</button>`}
                      </div>
                    </label>
                  </div>
                  <div class="row-end">
                    <button type="submit" class="${cx("btn btn-primary", s.savingAccount && "loading")}">${icon("check", { size: 15 })} Save profile</button>
                  </div>
                </form>`,
              })}
            </div>

            <!-- Password -->
            <div id="security">
              ${panel({
                code: "SECURITY",
                title: "Change Password",
                body: html`<form data-submit="changePassword" class="stack" novalidate>
                  <p class="muted small mt-0">Changing your password revokes all other active sessions and refreshes your current session token.</p>
                  <div class="form-grid-3">
                    <label class="field">
                      <span class="field-label">Current password<i class="req">*</i></span>
                      <input type="password" name="current_password" autocomplete="current-password" required />
                    </label>
                    <label class="field">
                      <span class="field-label">New password<i class="req">*</i></span>
                      <input type="password" name="new_password" autocomplete="new-password" required minlength="8" />
                    </label>
                    <label class="field">
                      <span class="field-label">Confirm new password<i class="req">*</i></span>
                      <input type="password" name="confirm_password" autocomplete="new-password" required minlength="8" />
                    </label>
                  </div>
                  ${s.pwError ? html`<p class="field-error" role="alert">${s.pwError}</p>` : ""}
                  <div class="row-end">
                    <button type="submit" class="${cx("btn btn-primary", s.savingPassword && "loading")}">${icon("lock", { size: 15 })} Update password</button>
                  </div>
                </form>`,
              })}
            </div>

            <!-- Sessions -->
            <div id="sessions">
              ${panel({
                code: "SESSIONS",
                title: `Active Sessions (${s.sessions.length})`,
                actions: html`<button type="button" class="btn btn-ghost btn-sm" data-action="reload">${icon("refresh", { size: 14 })} Refresh</button>`,
                body: s.sessions.length === 0
                  ? html`<p class="muted small">No active sessions found.</p>`
                  : html`<div>
                    ${s.sessions.map((sess) => html`<div class="session-row" data-key="ses-${sess.id}">
                      <div class="grow">
                        <div class="session-ua">
                          <span>${summarizeUA(sess.user_agent)}</span>
                          ${sess.current ? badge("Current session", "success", { dot: true }) : ""}
                        </div>
                        <div class="tiny mono muted">
                          ${sess.ip_address || "IP unavailable"}
                          · Last used ${timeAgo(sess.last_used_at || sess.created_at)}
                          · Signed in ${fmtDateTime(sess.created_at)}
                        </div>
                      </div>
                      ${!sess.current
                        ? html`<button type="button" class="btn btn-danger btn-xs" data-action="revokeSession" data-id="${sess.id}">Revoke</button>`
                        : html`<span class="tiny mono faint">This device</span>`}
                    </div>`)}
                  </div>`,
              })}
            </div>

            <!-- Plan & Limits -->
            <div id="plan">
              ${panel({
                code: "QUOTA",
                title: "Plan & Limits",
                body: html`<div class="stack">
                  <div class="row-between row-wrap">
                    <div>
                      <div class="small muted">Active tier</div>
                      <h2>${currentPlan.name} <span class="mono muted small">(${currentPlan.key})</span></h2>
                    </div>
                    ${u.role === "admin" ? badge("Admin — unlimited quotas", "accent") : ""}
                  </div>
                  ${s.plans.length ? html`<div class="plan-grid">
                    ${s.plans.map((p) => {
                      const isCur = p.key === u.plan;
                      const lim = p.limits || {};
                      return html`<div class="${cx("plan-card", isCur && "current")}" data-key="pl-${p.key}">
                        <div class="row-between">
                          <strong>${p.name}</strong>
                          ${isCur ? badge("Current", "accent") : ""}
                        </div>
                        <div class="plan-price">$${p.price_monthly ?? 0}<small>/mo</small></div>
                        <div class="plan-limits">
                          <span>Resumes <b>${lim.resumes ?? "—"}</b></span>
                          <span>AI generations/day <b>${lim.ai_generations_per_day ?? "—"}</b></span>
                          <span>Connections <b>${lim.connections ?? "—"}</b></span>
                          <span>Apps/day <b>${lim.applications_per_day ?? "—"}</b></span>
                          <span>Min scan interval <b>${lim.min_discovery_interval_minutes ?? "—"}m</b></span>
                        </div>
                      </div>`;
                    })}
                  </div>` : ""}
                </div>`,
              })}
            </div>

            <!-- Appearance -->
            <div id="appearance">
              ${panel({
                code: "DISPLAY",
                title: "Appearance",
                body: html`<div class="theme-picker" role="radiogroup" aria-label="Color theme">
                  <button type="button" class="${cx("theme-opt", s.theme === "dark" && "active")}" data-action="setTheme" data-value="dark" role="radio" aria-checked="${s.theme === "dark"}">
                    <span class="theme-swatch dark" aria-hidden="true"></span>
                    <span><b>Carbon (Dark)</b><br /><span class="tiny muted">Low-glare command console</span></span>
                  </button>
                  <button type="button" class="${cx("theme-opt", s.theme === "light" && "active")}" data-action="setTheme" data-value="light" role="radio" aria-checked="${s.theme === "light"}">
                    <span class="theme-swatch light" aria-hidden="true"></span>
                    <span><b>Paper (Light)</b><br /><span class="tiny muted">High-contrast daylight surface</span></span>
                  </button>
                </div>`,
              })}
            </div>

            <!-- Data export -->
            <div id="export">
              ${panel({
                code: "PORTABILITY",
                title: "Export Your Data",
                body: html`<div class="row-between row-wrap">
                  <p class="small text-2 mt-0 grow">Download a complete JSON archive of your profile, experiences, resumes, cover letters, answers, applications, interviews, offers, automation settings, and activity.</p>
                  <button type="button" class="${cx("btn btn-secondary", s.exporting && "loading")}" data-action="exportData">
                    ${icon("download", { size: 15 })} Download JSON archive
                  </button>
                </div>`,
              })}
            </div>

            <!-- Danger Zone -->
            <div id="danger">
              <section class="panel danger-zone">
                ${hazard()}
                <header class="panel-head">
                  <div><span class="designation" style="color:var(--danger)">IRREVERSIBLE</span><h3 class="danger">Delete Account</h3></div>
                </header>
                <div class="panel-body stack">
                  ${callout("danger", "alert", html`Permanently removes your account, uploaded files, resumes, applications, connections, and history. This action cannot be undone.`)}
                  <form data-submit="deleteAccount" class="stack-sm" novalidate>
                    <div class="form-grid">
                      <label class="field">
                        <span class="field-label">Current password<i class="req">*</i></span>
                        <input type="password" name="password" autocomplete="current-password" required />
                      </label>
                      <label class="field">
                        <span class="field-label">Type <code>DELETE</code> to confirm<i class="req">*</i></span>
                        <input name="confirm" placeholder="DELETE" autocomplete="off" required />
                      </label>
                    </div>
                    ${s.delError ? html`<p class="field-error" role="alert">${s.delError}</p>` : ""}
                    <div class="row-end">
                      <button type="submit" class="${cx("btn btn-danger", s.deleting && "loading")}">${icon("trash", { size: 15 })} Delete my account</button>
                    </div>
                  </form>
                </div>
              </section>
            </div>
          </div>
        </div>
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.load(v),
      setTheme(e, el, v) {
        const theme = el.dataset.value === "light" ? "light" : "dark";
        applyTheme(theme);
        v.set({ theme });
      },
      async saveAccount(e, form, data, v) {
        v.set({ savingAccount: true });
        try {
          const res = await api.patch("/auth/me", {
            full_name: data.full_name?.trim() || "",
            timezone: data.timezone || "UTC",
          });
          const user = res?.user || res;
          store.set({ user });
          v.set({ savingAccount: false, user });
          toast("Account updated", "success");
        } catch (err) {
          v.set({ savingAccount: false });
          notifyError(err, "Could not update account");
        }
      },
      async resendVerification(e, el) {
        await withBusy(el, async () => {
          try {
            const res = await api.post("/auth/resend-verification");
            toast(res?.message || "Verification email requested", "success");
          } catch (err) {
            notifyError(err, "Could not send verification email");
          }
        });
      },
      async changePassword(e, form, data, v) {
        if (!data.current_password || !data.new_password) {
          return v.set({ pwError: "Enter both your current and new password." });
        }
        if (data.new_password !== data.confirm_password) {
          return v.set({ pwError: "New passwords do not match." });
        }
        v.set({ savingPassword: true, pwError: "" });
        try {
          const res = await api.post("/auth/change-password", {
            current_password: data.current_password,
            new_password: data.new_password,
          });
          if (res?.access_token) await signIn(res);
          form.reset();
          v.set({ savingPassword: false });
          toast("Password updated; other sessions revoked", "success");
          await v.load(v);
        } catch (err) {
          v.set({ savingPassword: false, pwError: validationText(err) });
        }
      },
      async revokeSession(e, el, v) {
        const ok = await confirmDialog({
          title: "Revoke this session?",
          message: "That device will be signed out immediately.",
          confirmLabel: "Revoke",
          danger: true,
        });
        if (!ok) return;
        await withBusy(el, async () => {
          try {
            await api.del(`/auth/sessions/${el.dataset.id}`);
            toast("Session revoked", "success");
            await v.load(v);
          } catch (err) {
            notifyError(err, "Could not revoke session");
          }
        });
      },
      async exportData(e, el, v) {
        v.set({ exporting: true });
        try {
          await api.download("/auth/export", null, `careerbunker-export-${new Date().toISOString().slice(0, 10)}.json`);
          toast("Export downloaded", "success");
        } catch (err) {
          notifyError(err, "Export failed");
        } finally {
          v.set({ exporting: false });
        }
      },
      async deleteAccount(e, form, data, v) {
        if (data.confirm !== "DELETE") {
          return v.set({ delError: 'Type "DELETE" in all caps to confirm.' });
        }
        if (!data.password) {
          return v.set({ delError: "Enter your current password." });
        }
        const ok = await confirmDialog({
          title: "Permanently delete your account?",
          message: "All data will be erased immediately. There is no recovery option.",
          confirmLabel: "Delete forever",
          danger: true,
        });
        if (!ok) return;
        v.set({ deleting: true, delError: "" });
        try {
          await api.del("/auth/me", { password: data.password, confirm: "DELETE" });
          auth.clear();
          store.set({ user: null, unread: 0 });
          toast("Account deleted", "info");
          navigate("/login", { replace: true });
        } catch (err) {
          v.set({ deleting: false, delError: validationText(err) });
        }
      },
    },
  };
}
