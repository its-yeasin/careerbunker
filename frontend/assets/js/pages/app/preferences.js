// Job Preferences page (/app/preferences).
import { api } from "../../lib/api.js";
import { attr, html } from "../../lib/dom.js";
import { notifyError, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import {
  errorState, field, listField, loading, pageHeader, panel, select, toggle,
} from "../../components/widgets.js";
import { withBusy } from "../_kit.js";

const EMP_TYPES = [
  { value: "full_time", label: "Full-time" },
  { value: "part_time", label: "Part-time" },
  { value: "contract", label: "Contract" },
  { value: "freelance", label: "Freelance" },
  { value: "internship", label: "Internship" },
];

const SENIORITY = [
  { value: "entry", label: "Entry" },
  { value: "mid", label: "Mid" },
  { value: "senior", label: "Senior" },
  { value: "staff", label: "Staff" },
  { value: "principal", label: "Principal" },
  { value: "lead", label: "Lead" },
  { value: "manager", label: "Manager" },
  { value: "director", label: "Director" },
];

export default function preferences() {
  return {
    state: { prefs: null, loading: true, error: null },
    async init(view) {
      await view.actions.load(view);
    },
    render(s) {
      if (s.loading) return loading("Loading job preferences");
      if (s.error) return errorState(s.error, "reload");
      const p = s.prefs || {};
      const empSet = new Set(p.employment_types || ["full_time"]);
      const senSet = new Set(p.seniority_levels || []);

      return html`
        ${pageHeader({
          code: "DOSSIER-02 · TARGETING",
          title: "Job Preferences",
          description: "Define what counts as a strong fit. Saving automatically triggers a background re-score of discovered roles.",
        })}

        <form data-submit="save" class="stack">
          ${panel({
            code: "ROLE TARGETS",
            title: "Titles & keywords",
            body: html`<div class="form-grid">
              ${listField({ label: "Target titles", name: "target_titles", values: p.target_titles, placeholder: "Backend Engineer, Platform Engineer" })}
              ${listField({ label: "Required / preferred keywords", name: "keywords", values: p.keywords, placeholder: "Python, FastAPI, PostgreSQL, Kubernetes" })}
              ${listField({ label: "Excluded keywords", name: "excluded_keywords", values: p.excluded_keywords, placeholder: "Intern, Wordpress, Unpaid", cls: "full" })}
              <div class="field full">
                <span class="field-label">Employment types</span>
                <div class="check-grid">
                  ${EMP_TYPES.map((t) => html`<label class="check-pill"><input type="checkbox" name="employment_types" data-group="1" value="${t.value}" ${attr("checked", empSet.has(t.value))} /><span>${t.label}</span></label>`)}
                </div>
              </div>
              <div class="field full">
                <span class="field-label">Seniority levels</span>
                <div class="check-grid">
                  ${SENIORITY.map((t) => html`<label class="check-pill"><input type="checkbox" name="seniority_levels" data-group="1" value="${t.value}" ${attr("checked", senSet.has(t.value))} /><span>${t.label}</span></label>`)}
                </div>
              </div>
            </div>`,
          })}

          ${panel({
            code: "LOCATION & COMPENSATION",
            title: "Geography, remote mode & salary floor",
            body: html`<div class="stack">
              <div class="form-grid">
                ${select({
                  label: "Remote preference",
                  name: "remote_preference",
                  value: p.remote_preference || "remote",
                  options: [
                    { value: "remote", label: "Remote only" },
                    { value: "hybrid", label: "Hybrid" },
                    { value: "onsite", label: "On-site" },
                    { value: "any", label: "Any arrangement" },
                  ],
                })}
                ${listField({ label: "Preferred locations", name: "locations", values: p.locations, placeholder: "Remote, US, EU, Berlin" })}
                ${listField({ label: "Compatible timezones", name: "timezones", values: p.timezones, placeholder: "UTC, America/New_York, Europe/London" })}
                <div class="form-grid" style="gap:10px">
                  ${field({ label: "Minimum salary", name: "min_salary", type: "number", dataType: "number", min: 0, value: p.min_salary ?? "" })}
                  ${field({ label: "Currency", name: "salary_currency", value: p.salary_currency || "USD", placeholder: "USD" })}
                </div>
              </div>
              ${toggle({ label: "Needs visa sponsorship", name: "needs_visa_sponsorship", checked: !!p.needs_visa_sponsorship, help: "Prioritize employers open to sponsorship." })}
            </div>`,
          })}

          ${panel({
            code: "COMPANIES & SCORING",
            title: "Industries, allow/block lists & thresholds",
            body: html`<div class="form-grid">
              ${listField({ label: "Preferred industries", name: "industries", values: p.industries, placeholder: "Developer Tools, Fintech, Infrastructure" })}
              ${listField({ label: "Preferred companies", name: "preferred_companies", values: p.preferred_companies, placeholder: "Boost score for these employers" })}
              ${listField({ label: "Excluded companies", name: "excluded_companies", values: p.excluded_companies, placeholder: "Companies to filter out" })}
              <div class="form-grid" style="gap:10px">
                ${field({ label: "Recommended min score (0–100)", name: "min_match_score", type: "number", dataType: "number", min: 0, max: 100, value: p.min_match_score ?? 55 })}
                ${field({ label: "Max job age (days)", name: "max_job_age_days", type: "number", dataType: "number", min: 1, max: 365, value: p.max_job_age_days ?? 30 })}
              </div>
            </div>`,
          })}

          <div class="row-end">
            <button type="submit" class="btn btn-primary btn-lg">${icon("check", { size: 16 })} Save preferences & re-score</button>
          </div>
        </form>
      `;
    },
    actions: {
      async load(view) {
        view.set({ loading: !view.state.prefs, error: null });
        try {
          const prefs = await api.get("/preferences");
          view.set({ prefs, loading: false, error: null });
        } catch (err) {
          view.set({ loading: false, error: err });
        }
      },
      reload(e, el, view) { view.actions.load(view); },
      async save(e, form, data, view) {
        const btn = form.querySelector("button[type=submit]");
        await withBusy(btn, async () => {
          try {
            const payload = {
              ...data,
              employment_types: data.employment_types || [],
              seniority_levels: data.seniority_levels || [],
            };
            const saved = await api.put("/preferences", payload);
            view.set({ prefs: saved });
            toast("Preferences saved. Re-scoring queued.", "success");
          } catch (err) {
            notifyError(err);
          }
        });
      },
    },
  };
}
