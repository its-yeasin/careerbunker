// Admin Platform Settings — global feature flags, maintenance banner, defaults & safety kills.
import { api } from "../../lib/api.js";
import { cx, html } from "../../lib/dom.js";
import { notifyError, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import { errorState, hazard, loading, pageHeader, panel, select, toggle } from "../../components/widgets.js";
import { callout, validationText } from "../_ops.js";

export default function adminSettingsPage() {
  return {
    state: {
      loading: true,
      error: null,
      settings: null,
      saving: false,
      saveError: "",
      previewMaint: false,
      previewMaintMsg: "",
      previewAnn: "",
    },

    init(view) {
      return this.load(view);
    },

    async load(view) {
      view.set({ loading: !view.state.settings, error: null });
      try {
        const settings = await api.get("/admin/settings");
        view.set({
          loading: false,
          settings,
          previewMaint: !!settings.maintenance_mode,
          previewMaintMsg: settings.maintenance_message || "",
          previewAnn: settings.announcement || "",
        });
      } catch (err) {
        view.set({ loading: false, error: err });
      }
    },

    render(s) {
      if (s.loading) return loading("Loading platform settings");
      if (s.error) return errorState(s.error);
      const cfg = s.settings || {};

      return html`<div>
        ${pageHeader({
          code: "ADM-06 · GLOBAL",
          title: "Platform Settings",
          description: "Manage system-wide registration, maintenance mode, default signup plan, auto-apply kill switch, and global announcements.",
          actions: html`<button type="button" class="btn btn-secondary" data-action="reload">${icon("refresh", { size: 15 })} Refresh</button>`,
        })}

        <form data-submit="save" class="stack-lg" novalidate>
          ${s.previewMaint ? html`<div class="ack-box">
            ${hazard()}
            <div class="row">${icon("alert", { size: 17 })} <strong>Maintenance mode is enabled</strong></div>
            <p class="small text-2 mt-0">${s.previewMaintMsg || "Users will see the default maintenance banner."}</p>
          </div>` : ""}

          ${panel({
            code: "ACCESS",
            title: "Access & Onboarding",
            body: html`<div class="stack">
              <div>
                ${toggle({ label: "Registration open", name: "registration_open", checked: cfg.registration_open !== false, help: "Allow new users to create accounts on /register." })}
                ${toggle({ label: "Global auto-apply enabled", name: "global_auto_apply_enabled", checked: cfg.global_auto_apply_enabled !== false, help: "Master kill switch for automated submissions across all users." })}
              </div>
              <div class="form-grid">
                ${select({
                  label: "Default plan for new signups",
                  name: "default_plan",
                  value: cfg.default_plan || "free",
                  options: [
                    { value: "free", label: "Recruit (free)" },
                    { value: "pro", label: "Operator (pro)" },
                    { value: "team", label: "Command (team)" },
                  ],
                })}
                <label class="field">
                  <span class="field-label">Global minimum discovery interval (minutes)</span>
                  <input type="number" name="discovery_min_interval_minutes" data-type="number" min="5" max="10080" value="${cfg.discovery_min_interval_minutes ?? 15}" />
                  <span class="field-help">Hard floor enforced across all plans (5–10080 min).</span>
                </label>
              </div>
            </div>`,
          })}

          ${panel({
            code: "OPS",
            title: "Maintenance & Announcements",
            body: html`<div class="stack">
              ${toggle({ label: "Maintenance mode", name: "maintenance_mode", checked: s.previewMaint, change: "toggleMaint", help: "Pause non-essential operations and show a maintenance notice." })}
              <label class="field">
                <span class="field-label">Maintenance message</span>
                <textarea name="maintenance_message" rows="2" maxlength="1000" placeholder="Scheduled database upgrade in progress. Back shortly." data-input="editMaintMsg" data-debounce="100">${cfg.maintenance_message || ""}</textarea>
              </label>

              <label class="field">
                <span class="field-label">Global announcement banner</span>
                <textarea name="announcement" rows="2" maxlength="1000" placeholder="Optional banner shown across the app (leave blank to hide)." data-input="editAnn" data-debounce="100">${cfg.announcement || ""}</textarea>
              </label>

              ${s.previewAnn ? html`<div>
                <div class="designation mb-2">Announcement preview</div>
                <div class="admin-banner-preview">${icon("info", { size: 15 })} <span>${s.previewAnn}</span></div>
              </div>` : ""}
            </div>`,
          })}

          ${s.saveError ? callout("danger", "alert", s.saveError) : ""}

          <div class="row-end">
            <button type="submit" class="${cx("btn btn-primary btn-lg", s.saving && "loading")}">${icon("check", { size: 16 })} Save platform settings</button>
          </div>
        </form>
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.load(v),
      toggleMaint: (e, el, v) => v.set({ previewMaint: el.checked }),
      editMaintMsg: (e, el, v) => v.set({ previewMaintMsg: el.value }),
      editAnn: (e, el, v) => v.set({ previewAnn: el.value }),
      async save(e, form, data, v) {
        const body = {
          registration_open: !!data.registration_open,
          maintenance_mode: !!data.maintenance_mode,
          maintenance_message: String(data.maintenance_message || "").slice(0, 1000),
          default_plan: data.default_plan || "free",
          global_auto_apply_enabled: !!data.global_auto_apply_enabled,
          discovery_min_interval_minutes: data.discovery_min_interval_minutes ?? 15,
          announcement: String(data.announcement || "").slice(0, 1000),
        };
        v.set({ saving: true, saveError: "" });
        try {
          const updated = await api.put("/admin/settings", body);
          toast("Platform settings updated", "success");
          v.set({
            saving: false,
            settings: updated,
            previewMaint: !!updated.maintenance_mode,
            previewMaintMsg: updated.maintenance_message || "",
            previewAnn: updated.announcement || "",
          });
        } catch (err) {
          v.set({ saving: false, saveError: validationText(err) });
          notifyError(err, "Could not save platform settings");
        }
      },
    },
  };
}
