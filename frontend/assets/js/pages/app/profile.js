// Candidate Profile dossier (/app/profile).
import { api } from "../../lib/api.js";
import { attr, cx, html } from "../../lib/dom.js";
import { titleCase } from "../../lib/format.js";
import { confirmDialog, notifyError, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import {
  emptyState, errorState, field, loading, pageHeader, panel,
  progressBar, select, tabs, textarea, yesNo,
} from "../../components/widgets.js";
import { clone, dateRange, dateValue, formModal, listText, linesText, verifyFlag, withBusy } from "../_kit.js";

const TABS = [
  { key: "personal", label: "Personal" },
  { key: "experiences", label: "Experience" },
  { key: "educations", label: "Education" },
  { key: "skills", label: "Skills" },
  { key: "projects", label: "Projects" },
  { key: "certifications", label: "Certifications" },
  { key: "work_auth", label: "Work auth & availability" },
  { key: "salary", label: "Salary" },
];

const SKILL_CATEGORIES = ["technical", "language", "framework", "tool", "database", "cloud", "soft", "domain"];
const SKILL_LEVELS = ["beginner", "intermediate", "advanced", "expert"];

export default function profile() {
  return {
    state: {
      tab: "personal",
      data: null,
      loading: true,
      error: null,
      workAuthDraft: [],
      langDraft: [],
    },
    async init(view) {
      await view.actions.load(view);
    },
    render(s) {
      if (s.loading) return loading("Loading candidate dossier");
      if (s.error) return errorState(s.error, "reload");
      const d = s.data || { profile: {}, completeness: { score: 0, missing: [], unverified_count: 0 } };
      const pr = d.profile || {};
      const comp = d.completeness || { score: 0, missing: [], unverified_count: 0 };
      const tabItems = TABS.map((t) => {
        if (["experiences", "educations", "skills", "projects", "certifications"].includes(t.key)) {
          return { ...t, count: (d[t.key] || []).length };
        }
        return t;
      });

      return html`
        ${pageHeader({
          code: "DOSSIER-01 · PROFILE",
          title: "Candidate Profile",
          description: "Single source of truth for matching, tailored resumes, cover letters, and application verification.",
          actions: html`
            <a class="btn btn-secondary btn-sm" href="/onboarding">${icon("upload", { size: 14 })} Re-import resume</a>
            ${comp.unverified_count > 0 ? html`<button type="button" class="btn btn-success btn-sm" data-action="verifyAll">${icon("checkCircle", { size: 14 })} Verify all (${comp.unverified_count})</button>` : ""}
          `,
        })}

        <div class="completeness-panel">
          <div class="completeness-score">${comp.score ?? 0}%</div>
          <div class="completeness-info">
            <div class="row-between row-wrap">
              <strong class="small">Profile completeness</strong>
              <span class="tiny mono ${comp.unverified_count ? "warning" : "success"}">${comp.unverified_count ? `${comp.unverified_count} unverified fact(s)` : "All facts verified"}</span>
            </div>
            ${progressBar(comp.score ?? 0, { tone: comp.score >= 85 ? "success" : comp.score >= 50 ? "" : "warning" })}
            ${comp.missing?.length ? html`<div class="tiny muted">Missing: ${comp.missing.map((m) => titleCase(m)).join(", ")}</div>` : html`<div class="tiny success">All core dossier sections populated.</div>`}
          </div>
        </div>

        ${tabs(tabItems, s.tab, "tab")}

        ${s.tab === "personal" ? renderPersonal(pr)
          : s.tab === "experiences" ? renderExperiences(d.experiences || [])
          : s.tab === "educations" ? renderEducations(d.educations || [])
          : s.tab === "skills" ? renderSkills(d.skills || [])
          : s.tab === "projects" ? renderProjects(d.projects || [])
          : s.tab === "certifications" ? renderCertifications(d.certifications || [])
          : s.tab === "work_auth" ? renderWorkAuth(pr, s.workAuthDraft, s.langDraft)
          : renderSalary(pr)}
      `;
    },
    actions: {
      async load(view) {
        view.set({ loading: !view.state.data, error: null });
        try {
          const data = await api.get("/profile");
          view.set({
            data,
            loading: false,
            error: null,
            workAuthDraft: clone(data.profile?.work_authorization || []),
            langDraft: clone(data.profile?.languages || []),
          });
        } catch (err) {
          view.set({ loading: false, error: err });
        }
      },
      reload(e, el, view) { view.actions.load(view); },
      tab(e, el, view) { view.set({ tab: el.dataset.value }); },
      async saveProfile(e, form, data, view) {
        const btn = form.querySelector("button[type=submit]");
        await withBusy(btn, async () => {
          try {
            const payload = { ...data };
            if (view.state.tab === "work_auth") {
              payload.work_authorization = view.state.workAuthDraft.filter((r) => r.country || r.status);
              payload.languages = view.state.langDraft.filter((r) => r.name);
            }
            const res = await api.put("/profile", payload);
            view.set({
              data: res,
              workAuthDraft: clone(res.profile?.work_authorization || []),
              langDraft: clone(res.profile?.languages || []),
            });
            toast("Profile updated and marked verified.", "success");
          } catch (err) {
            notifyError(err);
          }
        });
      },
      addWorkAuth(e, el, view) {
        view.set({ workAuthDraft: [...view.state.workAuthDraft, { country: "", status: "", note: "" }] });
      },
      removeWorkAuth(e, el, view) {
        const next = [...view.state.workAuthDraft];
        next.splice(Number(el.dataset.index), 1);
        view.set({ workAuthDraft: next });
      },
      editWorkAuth(e, el, view) {
        const idx = Number(el.dataset.index);
        view.state.workAuthDraft[idx][el.dataset.field] = el.value;
      },
      addLang(e, el, view) {
        view.set({ langDraft: [...view.state.langDraft, { name: "", level: "fluent" }] });
      },
      removeLang(e, el, view) {
        const next = [...view.state.langDraft];
        next.splice(Number(el.dataset.index), 1);
        view.set({ langDraft: next });
      },
      editLang(e, el, view) {
        const idx = Number(el.dataset.index);
        view.state.langDraft[idx][el.dataset.field] = el.value;
      },
      async verifyRow(e, el, view) {
        const section = el.dataset.section;
        const id = el.dataset.id;
        await withBusy(el, async () => {
          try {
            const res = await api.post("/profile/verify", { section, ids: [id] });
            view.set({ data: res });
            toast("Marked verified.", "success");
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async verifySection(e, el, view) {
        const section = el.dataset.section;
        await withBusy(el, async () => {
          try {
            const res = await api.post("/profile/verify", { section, all: true });
            view.set({ data: res });
            toast(`All ${titleCase(section)} entries verified.`, "success");
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async verifyAll(e, el, view) {
        await withBusy(el, async () => {
          try {
            let res = await api.post("/profile/verify", { section: "profile", all: true });
            for (const sec of ["experiences", "educations", "skills", "projects", "certifications"]) {
              if ((res[sec] || []).some((r) => !r.verified)) {
                res = await api.post("/profile/verify", { section: sec, all: true });
              }
            }
            view.set({ data: res });
            toast("All profile facts verified.", "success");
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async deleteRow(e, el, view) {
        const section = el.dataset.section;
        const id = el.dataset.id;
        const ok = await confirmDialog({ title: "Delete entry?", message: "This removes the entry from your candidate dossier.", confirmLabel: "Delete", danger: true });
        if (!ok) return;
        try {
          await api.del(`/profile/${section}/${id}`);
          toast("Entry deleted.", "success");
          await view.actions.load(view);
        } catch (err) {
          notifyError(err);
        }
      },
      openCrud(e, el, view) {
        const section = el.dataset.section;
        const id = el.dataset.id;
        const existing = id ? (view.state.data?.[section] || []).find((r) => r.id === id) : null;
        openSectionModal(section, existing, () => view.actions.load(view));
      },
    },
  };
}

function renderPersonal(pr) {
  const vf = pr.verified_fields || {};
  const vfTag = (k) => (pr[k] ? verifyFlag(!!vf[k], { short: true }) : "");
  return panel({
    code: "PERSONAL",
    title: "Identity, links & summary",
    body: html`<form data-submit="saveProfile" class="stack">
      <div class="form-grid">
        <label class="field"><span class="field-label row-between"><span>Full name</span>${vfTag("full_name")}</span><input name="full_name" value="${pr.full_name || ""}" /></label>
        <label class="field"><span class="field-label row-between"><span>Headline</span>${vfTag("headline")}</span><input name="headline" value="${pr.headline || ""}" placeholder="Senior Systems Engineer" /></label>
        <label class="field"><span class="field-label row-between"><span>Email</span>${vfTag("email")}</span><input type="email" name="email" value="${pr.email || ""}" /></label>
        <label class="field"><span class="field-label row-between"><span>Phone</span>${vfTag("phone")}</span><input name="phone" value="${pr.phone || ""}" /></label>
        <label class="field"><span class="field-label row-between"><span>Location</span>${vfTag("location")}</span><input name="location" value="${pr.location || ""}" placeholder="City, Country" /></label>
        <label class="field"><span class="field-label">City</span><input name="city" value="${pr.city || ""}" /></label>
        <label class="field"><span class="field-label">Country</span><input name="country" value="${pr.country || ""}" /></label>
        <label class="field"><span class="field-label">Timezone</span><input name="timezone" value="${pr.timezone || ""}" placeholder="UTC, America/New_York…" /></label>
        <label class="field"><span class="field-label">Years of experience</span><input type="number" step="0.5" min="0" name="years_experience" data-type="number" value="${pr.years_experience ?? ""}" /></label>
        <label class="field"><span class="field-label">Website</span><input type="url" name="website" value="${pr.website || ""}" placeholder="https://" /></label>
        <label class="field"><span class="field-label">LinkedIn URL</span><input type="url" name="linkedin_url" value="${pr.linkedin_url || ""}" placeholder="https://linkedin.com/in/..." /></label>
        <label class="field"><span class="field-label">GitHub URL</span><input type="url" name="github_url" value="${pr.github_url || ""}" placeholder="https://github.com/..." /></label>
        <label class="field full"><span class="field-label">Portfolio URL</span><input type="url" name="portfolio_url" value="${pr.portfolio_url || ""}" placeholder="https://" /></label>
        ${textarea({ label: "Professional summary", name: "summary", rows: 5, cls: "full", value: pr.summary || "", placeholder: "Concise overview of your background, specialties, and target scope." })}
      </div>
      <div class="form-actions">
        <button type="submit" class="btn btn-primary">${icon("check", { size: 15 })} Save & verify personal info</button>
      </div>
    </form>`,
  });
}

function sectionActions(section, rows) {
  const unv = rows.filter((r) => !r.verified).length;
  return html`
    ${unv ? html`<button type="button" class="btn btn-success btn-xs" data-action="verifySection" data-section="${section}">${icon("check", { size: 13 })} Verify all (${unv})</button>` : ""}
    <button type="button" class="btn btn-primary btn-xs" data-action="openCrud" data-section="${section}">${icon("plus", { size: 13 })} Add</button>
  `;
}

function rowToolbar(section, row) {
  return html`<div class="row" style="gap:4px">
    ${verifyFlag(!!row.verified)}
    ${!row.verified ? html`<button type="button" class="btn btn-success btn-xs" data-action="verifyRow" data-section="${section}" data-id="${row.id}">Verify</button>` : ""}
    <button type="button" class="icon-btn sm" data-action="openCrud" data-section="${section}" data-id="${row.id}" aria-label="Edit">${icon("edit", { size: 15 })}</button>
    <button type="button" class="icon-btn sm" data-action="deleteRow" data-section="${section}" data-id="${row.id}" aria-label="Delete">${icon("trash", { size: 15 })}</button>
  </div>`;
}

function renderExperiences(rows) {
  return panel({
    code: "EXPERIENCE",
    title: "Work history",
    actions: sectionActions("experiences", rows),
    body: rows.length
      ? html`<div class="stack-sm">${rows.map((r) => html`<article class="entry-card" data-key="${r.id}">
          <div class="entry-card-head">
            <div>
              <div class="entry-title">${r.title} · ${r.company}</div>
              <div class="entry-sub">${[dateRange(r.start_date, r.end_date, r.is_current), r.location, r.employment_type ? titleCase(r.employment_type) : ""].filter(Boolean).join(" · ")}</div>
            </div>
            ${rowToolbar("experiences", r)}
          </div>
          ${r.description ? html`<p class="small text-2" style="margin:0">${r.description}</p>` : ""}
          ${(r.highlights || []).length ? html`<ul class="small text-2" style="margin:0;padding-left:18px">${r.highlights.map((h) => html`<li>${h}</li>`)}</ul>` : ""}
          ${(r.technologies || []).length ? html`<div class="chips">${r.technologies.map((t) => html`<span class="chip">${t}</span>`)}</div>` : ""}
        </article>`)}</div>`
      : emptyState({ iconName: "briefcase", title: "No work experience added", action: html`<button type="button" class="btn btn-primary btn-sm" data-action="openCrud" data-section="experiences">${icon("plus", { size: 14 })} Add experience</button>` }),
  });
}

function renderEducations(rows) {
  return panel({
    code: "EDUCATION",
    title: "Academic background",
    actions: sectionActions("educations", rows),
    body: rows.length
      ? html`<div class="stack-sm">${rows.map((r) => html`<article class="entry-card" data-key="${r.id}">
          <div class="entry-card-head">
            <div>
              <div class="entry-title">${[r.degree, r.field_of_study].filter(Boolean).join(" in ") || r.institution}</div>
              <div class="entry-sub">${[r.institution, dateRange(r.start_date, r.end_date, false), r.grade ? `Grade: ${r.grade}` : ""].filter(Boolean).join(" · ")}</div>
            </div>
            ${rowToolbar("educations", r)}
          </div>
          ${r.description ? html`<p class="small text-2" style="margin:0">${r.description}</p>` : ""}
        </article>`)}</div>`
      : emptyState({ iconName: "graduation", title: "No education added", action: html`<button type="button" class="btn btn-primary btn-sm" data-action="openCrud" data-section="educations">${icon("plus", { size: 14 })} Add education</button>` }),
  });
}

function renderSkills(rows) {
  const groups = {};
  rows.forEach((r) => { (groups[r.category || "technical"] ||= []).push(r); });
  return panel({
    code: "SKILLS",
    title: "Skills inventory",
    actions: sectionActions("skills", rows),
    body: rows.length
      ? html`<div class="stack">${Object.entries(groups).map(([cat, list]) => html`<div class="skill-group">
          <div class="designation">${titleCase(cat)} (${list.length})</div>
          <div class="skill-chip-grid">
            ${list.map((sk) => html`<div class="${cx("skill-item", !sk.verified && "unverified")}" data-key="${sk.id}">
              <strong>${sk.name}</strong>
              ${sk.level ? html`<span class="skill-level">${sk.level}</span>` : ""}
              ${sk.years ? html`<span class="tiny mono muted">${sk.years}y</span>` : ""}
              ${!sk.verified ? html`<button type="button" class="btn btn-success btn-xs" data-action="verifyRow" data-section="skills" data-id="${sk.id}" title="Verify">Verify</button>` : ""}
              <button type="button" class="icon-btn sm" style="width:20px;height:20px" data-action="openCrud" data-section="skills" data-id="${sk.id}" aria-label="Edit ${sk.name}">${icon("edit", { size: 12 })}</button>
              <button type="button" class="icon-btn sm" style="width:20px;height:20px" data-action="deleteRow" data-section="skills" data-id="${sk.id}" aria-label="Delete ${sk.name}">${icon("x", { size: 12 })}</button>
            </div>`)}
          </div>
        </div>`)}</div>`
      : emptyState({ iconName: "code", title: "No skills added", action: html`<button type="button" class="btn btn-primary btn-sm" data-action="openCrud" data-section="skills">${icon("plus", { size: 14 })} Add skill</button>` }),
  });
}

function renderProjects(rows) {
  return panel({
    code: "PROJECTS",
    title: "Selected projects",
    actions: sectionActions("projects", rows),
    body: rows.length
      ? html`<div class="stack-sm">${rows.map((r) => html`<article class="entry-card" data-key="${r.id}">
          <div class="entry-card-head">
            <div>
              <div class="entry-title">${r.name}${r.role ? ` · ${r.role}` : ""}</div>
              <div class="entry-sub">${dateRange(r.start_date, r.end_date, false)}${r.url ? html` · <a class="link" href="${r.url}" target="_blank" rel="noopener noreferrer" data-external>${r.url}</a>` : ""}</div>
            </div>
            ${rowToolbar("projects", r)}
          </div>
          ${r.description ? html`<p class="small text-2" style="margin:0">${r.description}</p>` : ""}
          ${(r.technologies || []).length ? html`<div class="chips">${r.technologies.map((t) => html`<span class="chip">${t}</span>`)}</div>` : ""}
        </article>`)}</div>`
      : emptyState({ iconName: "folder", title: "No projects added", action: html`<button type="button" class="btn btn-primary btn-sm" data-action="openCrud" data-section="projects">${icon("plus", { size: 14 })} Add project</button>` }),
  });
}

function renderCertifications(rows) {
  return panel({
    code: "CERTIFICATIONS",
    title: "Licenses & certifications",
    actions: sectionActions("certifications", rows),
    body: rows.length
      ? html`<div class="stack-sm">${rows.map((r) => html`<article class="entry-card" data-key="${r.id}">
          <div class="entry-card-head">
            <div>
              <div class="entry-title">${r.name}</div>
              <div class="entry-sub">${[r.issuer, r.issued_date ? `Issued ${r.issued_date}` : "", r.expires_date ? `Expires ${r.expires_date}` : ""].filter(Boolean).join(" · ")}</div>
            </div>
            ${rowToolbar("certifications", r)}
          </div>
          ${r.credential_url ? html`<a class="link small" href="${r.credential_url}" target="_blank" rel="noopener noreferrer" data-external>Verify credential</a>` : ""}
        </article>`)}</div>`
      : emptyState({ iconName: "award", title: "No certifications added", action: html`<button type="button" class="btn btn-primary btn-sm" data-action="openCrud" data-section="certifications">${icon("plus", { size: 14 })} Add certification</button>` }),
  });
}

function renderWorkAuth(pr, workAuthDraft, langDraft) {
  return panel({
    code: "ELIGIBILITY",
    title: "Work authorization, availability & languages",
    body: html`<form data-submit="saveProfile" class="stack">
      <div class="form-grid">
        ${yesNo({ label: "Requires visa sponsorship?", name: "requires_sponsorship", value: pr.requires_sponsorship })}
        ${yesNo({ label: "Willing to relocate?", name: "willing_to_relocate", value: pr.willing_to_relocate })}
        ${field({ label: "Availability", name: "availability", value: pr.availability || "", placeholder: "Immediately / Open to Q1 start" })}
        ${field({ label: "Notice period (days)", name: "notice_period_days", type: "number", dataType: "number", min: 0, value: pr.notice_period_days ?? "" })}
        ${field({ label: "Earliest start date", name: "earliest_start_date", type: "date", dataType: "nullable", value: dateValue(pr.earliest_start_date) })}
      </div>

      <div class="form-section">
        <div class="row-between mb-2">
          <div><strong>Work authorization by country</strong><div class="field-help">Used to ground eligibility screening answers.</div></div>
          <button type="button" class="btn btn-secondary btn-xs" data-action="addWorkAuth">${icon("plus", { size: 13 })} Add country</button>
        </div>
        <div class="stack-sm">
          ${workAuthDraft.length ? workAuthDraft.map((row, i) => html`<div class="inline-row-grid" data-key="wa-${i}">
            <label class="field"><span class="field-label">Country</span><input value="${row.country || ""}" data-index="${i}" data-field="country" data-input="editWorkAuth" placeholder="United States" /></label>
            <label class="field"><span class="field-label">Status</span><input value="${row.status || ""}" data-index="${i}" data-field="status" data-input="editWorkAuth" placeholder="Citizen / Work permit" /></label>
            <label class="field"><span class="field-label">Note</span><input value="${row.note || ""}" data-index="${i}" data-field="note" data-input="editWorkAuth" placeholder="Optional detail" /></label>
            <button type="button" class="icon-btn" data-action="removeWorkAuth" data-index="${i}" aria-label="Remove">${icon("trash", { size: 15 })}</button>
          </div>`) : html`<p class="small muted">No work authorization entries yet.</p>`}
        </div>
      </div>

      <div class="form-section">
        <div class="row-between mb-2">
          <div><strong>Languages</strong></div>
          <button type="button" class="btn btn-secondary btn-xs" data-action="addLang">${icon("plus", { size: 13 })} Add language</button>
        </div>
        <div class="stack-sm">
          ${langDraft.length ? langDraft.map((row, i) => html`<div class="lang-row-grid" data-key="lang-${i}">
            <label class="field"><span class="field-label">Language</span><input value="${row.name || ""}" data-index="${i}" data-field="name" data-input="editLang" placeholder="English" /></label>
            <label class="field"><span class="field-label">Proficiency</span><input value="${row.level || ""}" data-index="${i}" data-field="level" data-input="editLang" placeholder="Native / Fluent / Conversational" /></label>
            <button type="button" class="icon-btn" data-action="removeLang" data-index="${i}" aria-label="Remove">${icon("trash", { size: 15 })}</button>
          </div>`) : html`<p class="small muted">No languages listed yet.</p>`}
        </div>
      </div>

      <div class="form-actions">
        <button type="submit" class="btn btn-primary">${icon("check", { size: 15 })} Save eligibility & availability</button>
      </div>
    </form>`,
  });
}

function renderSalary(pr) {
  return panel({
    code: "COMPENSATION",
    title: "Salary expectations",
    body: html`<form data-submit="saveProfile" class="stack">
      <div class="form-grid">
        ${field({ label: "Minimum expectation", name: "salary_expectation_min", type: "number", dataType: "number", value: pr.salary_expectation_min ?? "", placeholder: "120000" })}
        ${field({ label: "Maximum / target", name: "salary_expectation_max", type: "number", dataType: "number", value: pr.salary_expectation_max ?? "", placeholder: "160000" })}
        ${field({ label: "Currency (ISO 4217)", name: "salary_currency", value: pr.salary_currency || "USD", placeholder: "USD" })}
        ${select({ label: "Pay period", name: "salary_period", value: pr.salary_period || "year", options: ["year", "month", "hour"] })}
      </div>
      <div class="form-actions">
        <button type="submit" class="btn btn-primary">${icon("check", { size: 15 })} Save compensation</button>
      </div>
    </form>`,
  });
}

function openSectionModal(section, existing, onDone) {
  const isEdit = !!existing;
  const titles = {
    experiences: isEdit ? "Edit Experience" : "Add Experience",
    educations: isEdit ? "Edit Education" : "Add Education",
    skills: isEdit ? "Edit Skill" : "Add Skill",
    projects: isEdit ? "Edit Project" : "Add Project",
    certifications: isEdit ? "Edit Certification" : "Add Certification",
  };
  formModal({
    title: titles[section] || "Entry",
    size: section === "skills" ? "sm" : "md",
    initial: existing || {},
    fields: (d) => {
      if (section === "experiences") {
        return html`<div class="form-grid">
          ${field({ label: "Company", name: "company", required: true, value: d.company || "" })}
          ${field({ label: "Job title", name: "title", required: true, value: d.title || "" })}
          ${field({ label: "Location", name: "location", value: d.location || "" })}
          ${select({ label: "Employment type", name: "employment_type", value: d.employment_type || "", placeholder: "Select…", options: ["full_time", "part_time", "contract", "freelance", "internship"] })}
          ${field({ label: "Start date", name: "start_date", type: "date", dataType: "nullable", value: dateValue(d.start_date) })}
          ${field({ label: "End date", name: "end_date", type: "date", dataType: "nullable", value: dateValue(d.end_date) })}
          <label class="check-row full"><input type="checkbox" name="is_current" ${attr("checked", !!d.is_current)} /><span>Currently work here</span></label>
          ${textarea({ label: "Description", name: "description", rows: 2, cls: "full", value: d.description || "" })}
          ${textarea({ label: "Highlights (one per line)", name: "highlights", dataType: "lines", rows: 4, cls: "full", value: linesText(d.highlights) })}
          ${field({ label: "Technologies (comma-separated)", name: "technologies", dataType: "list", cls: "full", value: listText(d.technologies) })}
        </div>`;
      }
      if (section === "educations") {
        return html`<div class="form-grid">
          ${field({ label: "Institution", name: "institution", required: true, cls: "full", value: d.institution || "" })}
          ${field({ label: "Degree", name: "degree", value: d.degree || "", placeholder: "B.Sc., M.Sc." })}
          ${field({ label: "Field of study", name: "field_of_study", value: d.field_of_study || "" })}
          ${field({ label: "Start date", name: "start_date", type: "date", dataType: "nullable", value: dateValue(d.start_date) })}
          ${field({ label: "End date", name: "end_date", type: "date", dataType: "nullable", value: dateValue(d.end_date) })}
          ${field({ label: "Grade / GPA", name: "grade", value: d.grade || "" })}
          ${textarea({ label: "Description", name: "description", rows: 3, cls: "full", value: d.description || "" })}
        </div>`;
      }
      if (section === "skills") {
        return html`<div class="stack">
          ${field({ label: "Skill name", name: "name", required: true, value: d.name || "" })}
          ${select({ label: "Category", name: "category", value: d.category || "technical", options: SKILL_CATEGORIES })}
          ${select({ label: "Level", name: "level", value: d.level || "", placeholder: "Unspecified", options: SKILL_LEVELS })}
          ${field({ label: "Years of experience", name: "years", type: "number", step: "0.5", min: 0, dataType: "number", value: d.years ?? "" })}
        </div>`;
      }
      if (section === "projects") {
        return html`<div class="form-grid">
          ${field({ label: "Project name", name: "name", required: true, value: d.name || "" })}
          ${field({ label: "Role", name: "role", value: d.role || "" })}
          ${field({ label: "URL", name: "url", type: "url", cls: "full", value: d.url || "" })}
          ${field({ label: "Start date", name: "start_date", type: "date", dataType: "nullable", value: dateValue(d.start_date) })}
          ${field({ label: "End date", name: "end_date", type: "date", dataType: "nullable", value: dateValue(d.end_date) })}
          ${textarea({ label: "Description", name: "description", rows: 4, cls: "full", value: d.description || "" })}
          ${field({ label: "Technologies (comma-separated)", name: "technologies", dataType: "list", cls: "full", value: listText(d.technologies) })}
        </div>`;
      }
      return html`<div class="form-grid">
        ${field({ label: "Certification name", name: "name", required: true, cls: "full", value: d.name || "" })}
        ${field({ label: "Issuer", name: "issuer", value: d.issuer || "" })}
        ${field({ label: "Credential URL", name: "credential_url", type: "url", value: d.credential_url || "" })}
        ${field({ label: "Issued date", name: "issued_date", type: "date", dataType: "nullable", value: dateValue(d.issued_date) })}
        ${field({ label: "Expires date", name: "expires_date", type: "date", dataType: "nullable", value: dateValue(d.expires_date) })}
      </div>`;
    },
    onSubmit: async (data) => {
      if (isEdit) await api.put(`/profile/${section}/${existing.id}`, data);
      else await api.post(`/profile/${section}`, data);
      toast(isEdit ? "Entry updated." : "Entry added.", "success");
      await onDone();
    },
  });
}
