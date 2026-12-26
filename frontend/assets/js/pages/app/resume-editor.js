// Split-view Resume Editor (/app/resumes/:id).
import { api } from "../../lib/api.js";
import { attr, cx, html } from "../../lib/dom.js";
import { titleCase } from "../../lib/format.js";
import { confirmDialog, notifyError, openModal, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import {
  badge, chips, errorState, loading, panel, scoreRing, select, tabs,
} from "../../components/widgets.js";
import {
  EXPORT_FORMATS, clone, closeDropdowns, debounce, dropdown,
  errorCallout, getPath, listText, linesText, readBound, setPath, withBusy,
} from "../_kit.js";

const DEFAULT_ORDER = ["summary", "skills", "experience", "projects", "education", "certifications"];

const SECTION_LABELS = {
  summary: "Summary",
  skills: "Skills",
  experience: "Experience",
  projects: "Projects",
  education: "Education",
  certifications: "Certifications",
};

const EDITOR_TABS = [
  { key: "basics", label: "Basics" },
  { key: "summary", label: "Summary" },
  { key: "skills", label: "Skills" },
  { key: "experience", label: "Experience" },
  { key: "education", label: "Education" },
  { key: "projects", label: "Projects" },
  { key: "certifications", label: "Certs" },
  { key: "layout", label: "Order & ATS" },
];

function normalizeContent(c) {
  const base = clone(c || {});
  base.basics = base.basics || {};
  base.summary = base.summary || "";
  base.skills = Array.isArray(base.skills) ? base.skills : [];
  base.experience = Array.isArray(base.experience) ? base.experience : [];
  base.education = Array.isArray(base.education) ? base.education : [];
  base.projects = Array.isArray(base.projects) ? base.projects : [];
  base.certifications = Array.isArray(base.certifications) ? base.certifications : [];
  base.sections_order = Array.isArray(base.sections_order) && base.sections_order.length ? base.sections_order : [...DEFAULT_ORDER];
  base.hidden_sections = Array.isArray(base.hidden_sections) ? base.hidden_sections : [];
  return base;
}

function renderPreview(content, template) {
  const b = content.basics || {};
  const hidden = new Set(content.hidden_sections || []);
  const order = content.sections_order || DEFAULT_ORDER;
  const contacts = [b.email, b.phone, b.location, b.website, b.linkedin, b.github].filter(Boolean);

  const sectionHtml = (key) => {
    if (hidden.has(key)) return "";
    if (key === "summary" && content.summary) {
      return html`<section><h2>Summary</h2><p style="margin:0;white-space:pre-wrap">${content.summary}</p></section>`;
    }
    if (key === "skills" && content.skills.length) {
      return html`<section><h2>Skills</h2>${content.skills.map((g) => html`<div class="doc-skill-line"><strong>${g.group || "Skills"}:</strong> ${(g.items || []).join(", ")}</div>`)}</section>`;
    }
    if (key === "experience" && content.experience.length) {
      return html`<section><h2>Experience</h2>${content.experience.map((e) => html`<div class="doc-entry">
        <div class="doc-row"><span>${e.title || ""}${e.company ? ` — ${e.company}` : ""}</span><span class="doc-meta">${[e.start, e.current ? "Present" : e.end].filter(Boolean).join(" – ")}</span></div>
        ${e.location ? html`<div class="doc-sub">${e.location}</div>` : ""}
        ${(e.bullets || []).length ? html`<ul>${e.bullets.filter(Boolean).map((bl) => html`<li>${bl}</li>`)}</ul>` : ""}
      </div>`)}</section>`;
    }
    if (key === "projects" && content.projects.length) {
      return html`<section><h2>Projects</h2>${content.projects.map((p) => html`<div class="doc-entry">
        <div class="doc-row"><span>${p.name || ""}</span><span class="doc-meta">${p.url || ""}</span></div>
        ${p.description ? html`<p style="margin:2px 0">${p.description}</p>` : ""}
        ${(p.technologies || []).length ? html`<div class="doc-sub">Tech: ${p.technologies.join(", ")}</div>` : ""}
        ${(p.bullets || []).length ? html`<ul>${p.bullets.filter(Boolean).map((bl) => html`<li>${bl}</li>`)}</ul>` : ""}
      </div>`)}</section>`;
    }
    if (key === "education" && content.education.length) {
      return html`<section><h2>Education</h2>${content.education.map((ed) => html`<div class="doc-entry">
        <div class="doc-row"><span>${ed.institution || ""}</span><span class="doc-meta">${[ed.start, ed.end].filter(Boolean).join(" – ")}</span></div>
        <div class="doc-sub">${[ed.degree, ed.field, ed.grade ? `Grade: ${ed.grade}` : ""].filter(Boolean).join(" · ")}</div>
      </div>`)}</section>`;
    }
    if (key === "certifications" && content.certifications.length) {
      return html`<section><h2>Certifications</h2>${content.certifications.map((ct) => html`<div class="doc-entry">
        <div class="doc-row"><span>${ct.name || ""}${ct.issuer ? ` — ${ct.issuer}` : ""}</span><span class="doc-meta">${ct.date || ""}</span></div>
      </div>`)}</section>`;
    }
    return "";
  };

  return html`<article class="${cx("doc-preview", `tpl-${template || "bunker"}`)}">
    <header>
      <h1>${b.name || "Untitled Candidate"}</h1>
      ${b.headline ? html`<div class="doc-headline">${b.headline}</div>` : ""}
      ${contacts.length ? html`<div class="doc-contact">${contacts.map((c) => html`<span>${c}</span>`)}</div>` : ""}
    </header>
    ${order.map(sectionHtml)}
  </article>`;
}

export default function resumeEditor({ params, navigate }) {
  const id = params.id;
  let autosave = null;

  const persist = async (view) => {
    if (!view.state.resume) return;
    view.set({ saveState: "saving" });
    try {
      const r = view.state.resume;
      const updated = await api.put(`/resumes/${id}`, {
        title: r.title,
        target_role: r.target_role || null,
        template: r.template,
        content: view.state.content,
      });
      view.state.resume = { ...view.state.resume, ...updated };
      view.set({ saveState: "saved" });
    } catch (err) {
      view.set({ saveState: "error" });
      notifyError(err, "Autosave failed");
    }
  };

  return {
    state: {
      resume: null,
      content: normalizeContent({}),
      tab: "basics",
      templates: [
        { key: "bunker", name: "Bunker" },
        { key: "classic", name: "Classic" },
        { key: "compact", name: "Compact" },
      ],
      jobs: [],
      atsJobId: "",
      atsReport: null,
      saveState: "saved",
      loading: true,
      error: null,
    },
    async init(view) {
      autosave = debounce(() => persist(view), 900);
      await view.actions.load(view);
    },
    onDestroy() {
      autosave?.cancel?.();
    },
    render(s) {
      if (s.loading) return loading("Opening resume editor");
      if (s.error) return errorState(s.error, "reload");
      const r = s.resume;
      const c = s.content;
      const saveLabel = { saved: "Saved", saving: "Saving…", dirty: "Unsaved changes", error: "Save failed" }[s.saveState] || "";

      return html`
        <div class="mb-2">
          <a class="btn btn-ghost btn-xs" href="/app/resumes">${icon("chevronLeft", { size: 14 })} All resumes</a>
        </div>

        <div class="editor-topbar">
          <div class="editor-topbar-left">
            <input type="text" value="${r.title || ""}" aria-label="Resume title" data-input="metaChange" data-key="title" data-debounce="200" />
            <input type="text" value="${r.target_role || ""}" placeholder="Target role…" aria-label="Target role" data-input="metaChange" data-key="target_role" data-debounce="200" style="max-width:200px;font-weight:400" />
            <select aria-label="Template" style="width:auto" data-change="setTemplate">
              ${s.templates.map((t) => html`<option value="${t.key}" ${attr("selected", r.template === t.key)}>${t.name}</option>`)}
            </select>
            <span class="${cx("save-state", s.saveState)}">${saveLabel}</span>
          </div>
          <div class="row row-wrap" style="gap:6px">
            <button type="button" class="btn btn-secondary btn-sm" data-action="syncProfile" title="Rebuild content from Candidate Profile">${icon("refresh", { size: 14 })} Sync profile</button>
            <button type="button" class="btn btn-secondary btn-sm" data-action="openTailor">${icon("wand", { size: 14 })} Tailor to job</button>
            <button type="button" class="btn btn-secondary btn-sm" data-action="saveNow">${icon("check", { size: 14 })} Save</button>
            ${dropdown({
              label: "Export",
              iconName: "download",
              btnCls: "btn btn-primary btn-sm",
              items: EXPORT_FORMATS.map((f) => ({ ...f, action: "exportFmt" })),
            })}
          </div>
        </div>

        <div class="resume-editor-layout">
          <div class="stack">
            <section class="panel">
              <div class="panel-body">
                ${tabs(EDITOR_TABS, s.tab, "tab")}
                ${s.tab === "basics" ? renderBasics(c)
                  : s.tab === "summary" ? renderSummary(c)
                  : s.tab === "skills" ? renderSkillsEditor(c)
                  : s.tab === "experience" ? renderExpEditor(c)
                  : s.tab === "education" ? renderEduEditor(c)
                  : s.tab === "projects" ? renderProjEditor(c)
                  : s.tab === "certifications" ? renderCertEditor(c)
                  : renderLayoutAndAts(s)}
              </div>
            </section>
          </div>

          <div class="resume-preview-col">
            <div class="panel">
              <div class="panel-head">
                <div><span class="designation">ATS CHECK</span><h3>Score & keywords</h3></div>
                <div class="row" style="gap:8px">
                  ${s.atsReport ? scoreRing(s.atsReport.score, 46) : r.ats_score != null ? scoreRing(r.ats_score, 46) : ""}
                  <button type="button" class="btn btn-secondary btn-xs" data-action="runAts">${icon("target", { size: 13 })} Check ATS</button>
                </div>
              </div>
              <div class="panel-body stack-sm">
                <select aria-label="Target job for ATS check" data-change="setAtsJob">
                  <option value="" ${attr("selected", !s.atsJobId)}>General ATS check (no specific job)</option>
                  ${s.jobs.map((uj) => html`<option value="${uj.id}" ${attr("selected", s.atsJobId === uj.id)}>${uj.job?.title || "Job"} — ${uj.job?.company || ""}</option>`)}
                </select>
                ${s.atsReport ? html`<div class="stack-sm mt-2">
                  <div class="ats-check-list">
                    ${(s.atsReport.checks || []).map((ck) => html`<div class="${cx("ats-check-item", ck.status)}">
                      ${icon(ck.status === "pass" ? "checkCircle" : "alert", { size: 14 })}
                      <div><strong>${ck.label}</strong><div class="muted">${ck.detail}</div></div>
                    </div>`)}
                  </div>
                  ${s.atsReport.keywords?.matched?.length ? html`<div><div class="tiny mono muted mb-2">Matched keywords</div>${chips(s.atsReport.keywords.matched, { tone: "success", max: 14 })}</div>` : ""}
                  ${s.atsReport.keywords?.missing?.length ? html`<div><div class="tiny mono muted mb-2">Missing keywords</div>${chips(s.atsReport.keywords.missing, { tone: "danger", max: 14 })}</div>` : ""}
                </div>` : html`<p class="tiny muted" style="margin:0">Run ATS check to audit formatting, section completeness, and keyword alignment.</p>`}
              </div>
            </div>

            <div class="doc-preview-wrap" aria-label="Live resume preview">
              ${renderPreview(c, r.template)}
            </div>
          </div>
        </div>
      `;
    },
    actions: {
      async load(view) {
        view.set({ loading: true, error: null });
        try {
          const [resume, tplRes, jobsRes] = await Promise.all([
            api.get(`/resumes/${id}`),
            api.get("/resumes/templates").catch(() => null),
            api.get("/jobs", { view: "all", page_size: 50, sort: "score" }).catch(() => ({ items: [] })),
          ]);
          view.set({
            resume,
            content: normalizeContent(resume.content),
            templates: tplRes?.items || view.state.templates,
            jobs: jobsRes?.items || [],
            atsReport: resume.ats_report && Object.keys(resume.ats_report).length ? resume.ats_report : null,
            saveState: "saved",
            loading: false,
            error: null,
          });
        } catch (err) {
          view.set({ loading: false, error: err });
        }
      },
      reload(e, el, view) { view.actions.load(view); },
      tab(e, el, view) { view.set({ tab: el.dataset.value }); },
      markDirty(view) {
        view.set({ saveState: "dirty" });
        autosave?.();
      },
      metaChange(e, el, view) {
        view.state.resume[el.dataset.key] = el.value;
        view.actions.markDirty(view);
      },
      setTemplate(e, el, view) {
        view.state.resume.template = el.value;
        view.actions.markDirty(view);
      },
      bind(e, el, view) {
        setPath(view.state.content, el.dataset.path, readBound(el));
        view.actions.markDirty(view);
      },
      addItem(e, el, view) {
        const sec = el.dataset.section;
        const tpl = {
          skills: { group: "", items: [] },
          experience: { company: "", title: "", location: "", start: "", end: "", current: false, bullets: [] },
          education: { institution: "", degree: "", field: "", start: "", end: "", grade: "" },
          projects: { name: "", url: "", description: "", bullets: [], technologies: [] },
          certifications: { name: "", issuer: "", date: "" },
        }[sec];
        if (!tpl) return;
        view.state.content[sec].push(tpl);
        view.actions.markDirty(view);
      },
      removeItem(e, el, view) {
        const sec = el.dataset.section;
        view.state.content[sec].splice(Number(el.dataset.index), 1);
        view.actions.markDirty(view);
      },
      moveSection(e, el, view) {
        const idx = Number(el.dataset.index);
        const dir = Number(el.dataset.dir);
        const order = [...view.state.content.sections_order];
        const next = idx + dir;
        if (next < 0 || next >= order.length) return;
        [order[idx], order[next]] = [order[next], order[idx]];
        view.state.content.sections_order = order;
        view.actions.markDirty(view);
      },
      toggleSection(e, el, view) {
        const sec = el.dataset.section;
        const hidden = new Set(view.state.content.hidden_sections || []);
        if (hidden.has(sec)) hidden.delete(sec);
        else hidden.add(sec);
        view.state.content.hidden_sections = Array.from(hidden);
        view.actions.markDirty(view);
      },
      async saveNow(e, el, view) {
        autosave?.cancel?.();
        await withBusy(el, () => persist(view));
        if (view.state.saveState === "saved") toast("Resume saved.", "success");
      },
      async syncProfile(e, el, view) {
        const ok = await confirmDialog({
          title: "Sync from Candidate Profile?",
          message: "Rebuilds this resume's content from your current Candidate Profile. Manual edits on this version may be replaced.",
          confirmLabel: "Sync now",
        });
        if (!ok) return;
        await withBusy(el, async () => {
          try {
            const updated = await api.post(`/resumes/${id}/sync-profile`);
            view.set({ resume: updated, content: normalizeContent(updated.content), saveState: "saved" });
            toast("Resume synced from profile.", "success");
          } catch (err) {
            notifyError(err);
          }
        });
      },
      setAtsJob(e, el, view) {
        view.set({ atsJobId: el.value });
      },
      async runAts(e, el, view) {
        await withBusy(el, async () => {
          try {
            await persist(view);
            const report = await api.get(`/resumes/${id}/ats-check`, view.state.atsJobId ? { job_id: view.state.atsJobId } : undefined);
            view.set({ atsReport: report, resume: { ...view.state.resume, ats_score: report.score } });
            toast(`ATS score: ${report.score}/100.`, "success");
          } catch (err) {
            notifyError(err);
          }
        });
      },
      openTailor(e, el, view) {
        const jobs = view.state.jobs || [];
        const modalView = {
          state: { error: null, result: null },
          render: (ms) => ms.result
            ? html`<div class="stack">
                <div class="callout callout-success">${icon("checkCircle", { size: 16 })}<div><strong>Tailored resume created!</strong> Only existing facts were reordered or filtered.</div></div>
                ${(ms.result.changes || []).length ? html`<ul class="small text-2" style="margin:0;padding-left:18px">${ms.result.changes.map((ch) => html`<li>${ch}</li>`)}</ul>` : ""}
                <footer class="modal-foot">
                  <button type="button" class="btn btn-ghost" data-action="close">Stay here</button>
                  <button type="button" class="btn btn-primary" data-action="openNew">Open tailored resume</button>
                </footer>
              </div>`
            : html`<form data-submit="submit" class="stack">
                <p class="small muted" style="margin:0">Creates a tailored copy targeting the selected job. Never invents employers, titles, dates, or unverified skills.</p>
                ${jobs.length
                  ? select({ label: "Target job", name: "job_id", value: jobs[0]?.id, options: jobs.map((uj) => ({ value: uj.id, label: `${uj.job?.title || "Job"} — ${uj.job?.company || ""}` })) })
                  : html`<div class="callout callout-warning">${icon("alert", { size: 15 })}<div>No discovered jobs yet. Import or discover a job first.</div></div>`}
                ${errorCallout(ms.error)}
                <footer class="modal-foot">
                  <button type="button" class="btn btn-ghost" data-action="close">Cancel</button>
                  <button type="submit" class="btn btn-primary" ${jobs.length ? "" : "disabled"}>${icon("wand", { size: 15 })} Tailor copy</button>
                </footer>
              </form>`,
          actions: {
            close(ev, b, v) { v.close(undefined); },
            openNew(ev, b, v) { const nid = v.state.result.id; v.close(nid); navigate(`/app/resumes/${nid}`); },
            async submit(ev, form, data, v) {
              const btn = form.querySelector("button[type=submit]");
              await withBusy(btn, async () => {
                try {
                  const res = await api.post(`/resumes/${id}/tailor`, { job_id: data.job_id });
                  v.set({ result: res });
                } catch (err) {
                  v.set({ error: err });
                }
              });
            },
          },
        };
        openModal({ title: "Tailor Resume to Job", size: "md", view: modalView });
      },
      async exportFmt(e, el, view) {
        closeDropdowns(view.el);
        const fmt = el.dataset.value;
        const slug = String(view.state.resume?.title || "resume").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "resume";
        try {
          await persist(view);
          await api.download(`/resumes/${id}/export`, { format: fmt }, `${slug}.${fmt}`);
          toast(`Exported ${fmt.toUpperCase()}.`, "success");
        } catch (err) {
          notifyError(err);
        }
      },
    },
  };
}

function renderBasics(c) {
  const b = c.basics || {};
  return html`<div class="form-grid">
    <label class="field"><span class="field-label">Full name</span><input value="${b.name || ""}" data-path="basics.name" data-input="bind" data-debounce="150" /></label>
    <label class="field"><span class="field-label">Headline</span><input value="${b.headline || ""}" data-path="basics.headline" data-input="bind" data-debounce="150" /></label>
    <label class="field"><span class="field-label">Email</span><input type="email" value="${b.email || ""}" data-path="basics.email" data-input="bind" data-debounce="150" /></label>
    <label class="field"><span class="field-label">Phone</span><input value="${b.phone || ""}" data-path="basics.phone" data-input="bind" data-debounce="150" /></label>
    <label class="field"><span class="field-label">Location</span><input value="${b.location || ""}" data-path="basics.location" data-input="bind" data-debounce="150" /></label>
    <label class="field"><span class="field-label">Website</span><input value="${b.website || ""}" data-path="basics.website" data-input="bind" data-debounce="150" /></label>
    <label class="field"><span class="field-label">LinkedIn</span><input value="${b.linkedin || ""}" data-path="basics.linkedin" data-input="bind" data-debounce="150" /></label>
    <label class="field"><span class="field-label">GitHub</span><input value="${b.github || ""}" data-path="basics.github" data-input="bind" data-debounce="150" /></label>
  </div>`;
}

function renderSummary(c) {
  return html`<label class="field">
    <span class="field-label">Professional summary</span>
    <textarea rows="8" data-path="summary" data-input="bind" data-debounce="150" placeholder="Crisp 2–4 line summary grounded in verified facts…">${c.summary || ""}</textarea>
  </label>`;
}

function renderSkillsEditor(c) {
  return html`<div class="stack-sm">
    ${c.skills.map((g, i) => html`<div class="entry-editor-card" data-key="sk-${i}">
      <div class="row-between">
        <strong class="tiny mono muted">GROUP ${i + 1}</strong>
        <button type="button" class="icon-btn sm" data-action="removeItem" data-section="skills" data-index="${i}" aria-label="Remove group">${icon("trash", { size: 14 })}</button>
      </div>
      <div class="form-grid">
        <label class="field"><span class="field-label">Group label</span><input value="${g.group || ""}" data-path="skills.${i}.group" data-input="bind" data-debounce="150" placeholder="Languages" /></label>
        <label class="field"><span class="field-label">Skills (comma-separated)</span><input value="${listText(g.items)}" data-path="skills.${i}.items" data-kind="list" data-input="bind" data-debounce="150" placeholder="Python, Go, TypeScript" /></label>
      </div>
    </div>`)}
    <button type="button" class="btn btn-secondary btn-sm" data-action="addItem" data-section="skills">${icon("plus", { size: 14 })} Add skill group</button>
  </div>`;
}

function renderExpEditor(c) {
  return html`<div class="stack-sm">
    ${c.experience.map((e, i) => html`<div class="entry-editor-card" data-key="exp-${i}">
      <div class="row-between">
        <strong class="small">${e.title || e.company || `Role ${i + 1}`}</strong>
        <button type="button" class="icon-btn sm" data-action="removeItem" data-section="experience" data-index="${i}" aria-label="Remove experience">${icon("trash", { size: 14 })}</button>
      </div>
      <div class="form-grid">
        <label class="field"><span class="field-label">Title</span><input value="${e.title || ""}" data-path="experience.${i}.title" data-input="bind" data-debounce="150" /></label>
        <label class="field"><span class="field-label">Company</span><input value="${e.company || ""}" data-path="experience.${i}.company" data-input="bind" data-debounce="150" /></label>
        <label class="field"><span class="field-label">Location</span><input value="${e.location || ""}" data-path="experience.${i}.location" data-input="bind" data-debounce="150" /></label>
        <div class="form-grid" style="gap:8px">
          <label class="field"><span class="field-label">Start</span><input value="${e.start || ""}" data-path="experience.${i}.start" data-input="bind" data-debounce="150" placeholder="2023-01" /></label>
          <label class="field"><span class="field-label">End</span><input value="${e.end || ""}" data-path="experience.${i}.end" data-input="bind" data-debounce="150" placeholder="Present" /></label>
        </div>
        <label class="check-row full"><input type="checkbox" ${attr("checked", !!e.current)} data-path="experience.${i}.current" data-change="bind" /><span>Current role</span></label>
        <label class="field full"><span class="field-label">Bullet points (one per line)</span><textarea rows="4" data-path="experience.${i}.bullets" data-kind="lines" data-input="bind" data-debounce="150">${linesText(e.bullets)}</textarea></label>
      </div>
    </div>`)}
    <button type="button" class="btn btn-secondary btn-sm" data-action="addItem" data-section="experience">${icon("plus", { size: 14 })} Add experience</button>
  </div>`;
}

function renderEduEditor(c) {
  return html`<div class="stack-sm">
    ${c.education.map((ed, i) => html`<div class="entry-editor-card" data-key="edu-${i}">
      <div class="row-between">
        <strong class="small">${ed.institution || `Education ${i + 1}`}</strong>
        <button type="button" class="icon-btn sm" data-action="removeItem" data-section="education" data-index="${i}" aria-label="Remove education">${icon("trash", { size: 14 })}</button>
      </div>
      <div class="form-grid">
        <label class="field full"><span class="field-label">Institution</span><input value="${ed.institution || ""}" data-path="education.${i}.institution" data-input="bind" data-debounce="150" /></label>
        <label class="field"><span class="field-label">Degree</span><input value="${ed.degree || ""}" data-path="education.${i}.degree" data-input="bind" data-debounce="150" /></label>
        <label class="field"><span class="field-label">Field</span><input value="${ed.field || ""}" data-path="education.${i}.field" data-input="bind" data-debounce="150" /></label>
        <label class="field"><span class="field-label">Start</span><input value="${ed.start || ""}" data-path="education.${i}.start" data-input="bind" data-debounce="150" /></label>
        <label class="field"><span class="field-label">End</span><input value="${ed.end || ""}" data-path="education.${i}.end" data-input="bind" data-debounce="150" /></label>
        <label class="field"><span class="field-label">Grade / GPA</span><input value="${ed.grade || ""}" data-path="education.${i}.grade" data-input="bind" data-debounce="150" /></label>
      </div>
    </div>`)}
    <button type="button" class="btn btn-secondary btn-sm" data-action="addItem" data-section="education">${icon("plus", { size: 14 })} Add education</button>
  </div>`;
}

function renderProjEditor(c) {
  return html`<div class="stack-sm">
    ${c.projects.map((p, i) => html`<div class="entry-editor-card" data-key="proj-${i}">
      <div class="row-between">
        <strong class="small">${p.name || `Project ${i + 1}`}</strong>
        <button type="button" class="icon-btn sm" data-action="removeItem" data-section="projects" data-index="${i}" aria-label="Remove project">${icon("trash", { size: 14 })}</button>
      </div>
      <div class="form-grid">
        <label class="field"><span class="field-label">Name</span><input value="${p.name || ""}" data-path="projects.${i}.name" data-input="bind" data-debounce="150" /></label>
        <label class="field"><span class="field-label">URL</span><input value="${p.url || ""}" data-path="projects.${i}.url" data-input="bind" data-debounce="150" /></label>
        <label class="field full"><span class="field-label">Description</span><textarea rows="2" data-path="projects.${i}.description" data-input="bind" data-debounce="150">${p.description || ""}</textarea></label>
        <label class="field full"><span class="field-label">Bullets (one per line)</span><textarea rows="2" data-path="projects.${i}.bullets" data-kind="lines" data-input="bind" data-debounce="150">${linesText(p.bullets)}</textarea></label>
        <label class="field full"><span class="field-label">Technologies (comma-separated)</span><input value="${listText(p.technologies)}" data-path="projects.${i}.technologies" data-kind="list" data-input="bind" data-debounce="150" /></label>
      </div>
    </div>`)}
    <button type="button" class="btn btn-secondary btn-sm" data-action="addItem" data-section="projects">${icon("plus", { size: 14 })} Add project</button>
  </div>`;
}

function renderCertEditor(c) {
  return html`<div class="stack-sm">
    ${c.certifications.map((ct, i) => html`<div class="entry-editor-card" data-key="cert-${i}">
      <div class="row-between">
        <strong class="small">${ct.name || `Certification ${i + 1}`}</strong>
        <button type="button" class="icon-btn sm" data-action="removeItem" data-section="certifications" data-index="${i}" aria-label="Remove certification">${icon("trash", { size: 14 })}</button>
      </div>
      <div class="form-grid-3">
        <label class="field"><span class="field-label">Name</span><input value="${ct.name || ""}" data-path="certifications.${i}.name" data-input="bind" data-debounce="150" /></label>
        <label class="field"><span class="field-label">Issuer</span><input value="${ct.issuer || ""}" data-path="certifications.${i}.issuer" data-input="bind" data-debounce="150" /></label>
        <label class="field"><span class="field-label">Date</span><input value="${ct.date || ""}" data-path="certifications.${i}.date" data-input="bind" data-debounce="150" placeholder="2025-06" /></label>
      </div>
    </div>`)}
    <button type="button" class="btn btn-secondary btn-sm" data-action="addItem" data-section="certifications">${icon("plus", { size: 14 })} Add certification</button>
  </div>`;
}

function renderLayoutAndAts(s) {
  const order = s.content.sections_order || DEFAULT_ORDER;
  const hidden = new Set(s.content.hidden_sections || []);
  return html`<div class="stack">
    <div>
      <div class="designation mb-2">Section order & visibility</div>
      <div class="section-order-list">
        ${order.map((sec, i) => html`<div class="${cx("section-order-item", hidden.has(sec) && "hidden-sec")}" data-key="ord-${sec}">
          <div class="row" style="gap:8px">
            <span class="tiny mono muted">${i + 1}.</span>
            <strong>${SECTION_LABELS[sec] || titleCase(sec)}</strong>
            ${hidden.has(sec) ? badge("Hidden", "neutral") : ""}
          </div>
          <div class="row" style="gap:4px">
            <button type="button" class="icon-btn sm" data-action="moveSection" data-index="${i}" data-dir="-1" ${attr("disabled", i === 0)} aria-label="Move up">${icon("chevronUp", { size: 14 })}</button>
            <button type="button" class="icon-btn sm" data-action="moveSection" data-index="${i}" data-dir="1" ${attr("disabled", i === order.length - 1)} aria-label="Move down">${icon("chevronDown", { size: 14 })}</button>
            <button type="button" class="icon-btn sm" data-action="toggleSection" data-section="${sec}" aria-label="${hidden.has(sec) ? "Show section" : "Hide section"}" title="${hidden.has(sec) ? "Show section" : "Hide section"}">${icon(hidden.has(sec) ? "eyeOff" : "eye", { size: 14 })}</button>
          </div>
        </div>`)}
      </div>
    </div>
    <p class="tiny muted" style="margin:0">Changes autosave automatically and update the live preview immediately.</p>
  </div>`;
}
