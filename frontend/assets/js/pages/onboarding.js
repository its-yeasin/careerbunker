// 5-step onboarding wizard (/onboarding).
import { api } from "../lib/api.js";
import { attr, cx, html, when } from "../lib/dom.js";
import { store } from "../lib/store.js";
import { notifyError, toast } from "../lib/ui.js";
import { refreshCounts } from "../main.js";
import { icon, logoMark } from "../components/icons.js";
import { field, hazard, listField, progressBar, select, textarea, toggle, yesNo } from "../components/widgets.js";
import { clone, errorCallout, getPath, listText, linesText, readBound, setPath, verifyFlag, withBusy } from "./_kit.js";

const STEPS = [
  { num: 1, key: "import", label: "Import" },
  { num: 2, key: "review", label: "Review" },
  { num: 3, key: "verify", label: "Verify" },
  { num: 4, key: "prefs", label: "Preferences" },
  { num: 5, key: "auto", label: "Automation" },
];

const EMPTY_PARSED = () => ({
  full_name: "", headline: "", email: "", phone: "", location: "",
  website: "", linkedin_url: "", github_url: "", portfolio_url: "",
  summary: "", years_experience: null,
  experiences: [], educations: [], skills: [], projects: [], certifications: [], languages: [],
});

export default function onboarding({ user, navigate }) {
  return {
    state: {
      step: 1,
      error: null,
      importMode: "file", // file | text
      pasteText: "",
      dragOver: false,
      importing: false,
      fileId: null,
      warnings: [],
      engine: "",
      textPreview: "",
      parsed: null,
      applyMode: "merge",
      createResume: true,
      profileData: null,
      profileLoading: false,
      prefs: null,
      prefsLoading: false,
      auto: null,
      autoLimits: null,
      autoLoading: false,
      ackAuto: false,
    },
    async init(view) {
      // Pre-check if user already has profile data when revisiting /onboarding.
      try {
        const p = await api.get("/profile");
        view.set({ profileData: p });
      } catch { /* ignore until step 3 */ }
    },
    afterRender(view) {
      const dz = view.el.querySelector(".dropzone");
      if (dz && !dz.dataset.bound) {
        dz.dataset.bound = "1";
        dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("over"); });
        dz.addEventListener("dragleave", () => dz.classList.remove("over"));
        dz.addEventListener("drop", (e) => {
          e.preventDefault();
          dz.classList.remove("over");
          const file = e.dataTransfer?.files?.[0];
          if (file) view.actions.handleFile(file, view);
        });
      }
    },
    render(s) {
      return html`<div class="ob-shell">
        <header class="ob-topbar">
          <a class="pub-brand" href="/app">
            ${logoMark(24)}
            <span class="brand-text"><span class="wordmark">CAREER<b>BUNKER</b></span><span class="brand-tag">Setup Wizard</span></span>
          </a>
          <div class="row">
            <span class="tiny mono muted">${user?.email || ""}</span>
            <button type="button" class="btn btn-ghost btn-sm" data-action="skipOnboarding">Skip for now</button>
          </div>
        </header>

        <div class="ob-body">
          <div class="steps" role="list" aria-label="Onboarding steps">
            ${STEPS.map((st) => html`<div class="${cx("step", s.step === st.num && "active", s.step > st.num && "done")}" role="listitem">
              <div class="step-bar"></div>
              <span class="step-label">0${st.num} · ${st.label}</span>
            </div>`)}
          </div>

          <section class="ob-card">
            ${hazard()}
            ${errorCallout(s.error)}
            ${s.step === 1 ? renderStep1(s)
              : s.step === 2 ? renderStep2(s)
              : s.step === 3 ? renderStep3(s)
              : s.step === 4 ? renderStep4(s)
              : renderStep5(s)}
          </section>
        </div>
      </div>`;
    },
    actions: {
      skipOnboarding() {
        sessionStorage.setItem("cb-skip-onboarding", "1");
        navigate("/app", { replace: true });
      },
      setImportMode(e, el, view) {
        view.set({ importMode: el.dataset.value, error: null });
      },
      pickFile(e, el, view) {
        const file = el.files?.[0];
        if (file) view.actions.handleFile(file, view);
      },
      async handleFile(file, view) {
        view.set({ importing: true, error: null });
        try {
          const res = await api.upload("/profile/import", file);
          view.set({
            importing: false,
            fileId: res.file_id || null,
            textPreview: res.text_preview || "",
            warnings: res.warnings || [],
            engine: res.engine || "local",
            parsed: { ...EMPTY_PARSED(), ...(res.parsed || {}) },
            step: 2,
          });
          toast("Resume parsed. Review and confirm imported details.", "success");
        } catch (err) {
          view.set({ importing: false, error: err });
        }
      },
      updatePaste(e, el, view) {
        view.state.pasteText = el.value;
      },
      async importText(e, el, view) {
        const text = String(view.state.pasteText || "").trim();
        if (!text) {
          view.set({ error: { message: "Paste your resume text before importing." } });
          return;
        }
        view.set({ error: null });
        await withBusy(el, async () => {
          try {
            const res = await api.post("/profile/import", { text });
            view.set({
              fileId: res.file_id || null,
              textPreview: res.text_preview || "",
              warnings: res.warnings || [],
              engine: res.engine || "local",
              parsed: { ...EMPTY_PARSED(), ...(res.parsed || {}) },
              step: 2,
            });
            toast("Resume text parsed. All imported facts are flagged unverified.", "success");
          } catch (err) {
            view.set({ error: err });
          }
        });
      },
      startManual(e, el, view) {
        view.set({ parsed: EMPTY_PARSED(), step: 3, error: null });
        view.actions.loadProfile(view);
      },
      bindParsed(e, el, view) {
        if (!view.state.parsed) return;
        setPath(view.state.parsed, el.dataset.path, readBound(el));
      },
      bindParsedSkills(e, el, view) {
        if (!view.state.parsed) return;
        const names = String(el.value || "").split(/[\n,]/).map((x) => x.trim()).filter(Boolean);
        view.state.parsed.skills = names.map((name) => ({ name, category: "technical" }));
      },
      removeParsedItem(e, el, view) {
        const sec = el.dataset.section;
        const idx = Number(el.dataset.index);
        if (!view.state.parsed?.[sec]) return;
        view.state.parsed[sec].splice(idx, 1);
        view.update();
      },
      addParsedExp(e, el, view) {
        view.state.parsed.experiences = [...(view.state.parsed.experiences || []), { company: "", title: "", location: "", start_date: null, end_date: null, is_current: false, description: "", highlights: [], technologies: [] }];
        view.update();
      },
      setApplyOption(e, el, view) {
        const key = el.dataset.key;
        view.set({ [key]: el.type === "checkbox" ? el.checked : el.value });
      },
      async applyImport(e, el, view) {
        const p = view.state.parsed;
        if (!p) return;
        view.set({ error: null });
        await withBusy(el, async () => {
          try {
            const cleaned = clone(p);
            cleaned.experiences = (cleaned.experiences || []).filter((x) => x.company || x.title);
            cleaned.educations = (cleaned.educations || []).filter((x) => x.institution || x.degree);
            cleaned.skills = (cleaned.skills || []).filter((x) => x.name);
            cleaned.projects = (cleaned.projects || []).filter((x) => x.name);
            cleaned.certifications = (cleaned.certifications || []).filter((x) => x.name);
            const res = await api.post("/profile/import/apply", {
              parsed: cleaned,
              mode: view.state.applyMode,
              create_resume: !!view.state.createResume,
              file_id: view.state.fileId || undefined,
            });
            view.set({ profileData: res.profile || null, step: 3 });
            toast("Imported to dossier as unverified. Confirm key facts below.", "success");
            if (!res.profile) await view.actions.loadProfile(view);
          } catch (err) {
            view.set({ error: err });
          }
        });
      },
      async loadProfile(view) {
        view.set({ profileLoading: true, error: null });
        try {
          const data = await api.get("/profile");
          view.set({ profileData: data, profileLoading: false });
        } catch (err) {
          view.set({ profileLoading: false, error: err });
        }
      },
      async verifyAll(e, el, view) {
        await withBusy(el, async () => {
          try {
            const res = await api.post("/profile/verify", { section: "profile", all: true });
            view.set({ profileData: res });
            for (const sec of ["experiences", "educations", "skills", "projects", "certifications"]) {
              if ((view.state.profileData?.[sec] || []).some((r) => !r.verified)) {
                const updated = await api.post("/profile/verify", { section: sec, all: true });
                view.set({ profileData: updated });
              }
            }
            toast("All dossier facts marked verified.", "success");
          } catch (err) {
            view.set({ error: err });
          }
        });
      },
      async verifySection(e, el, view) {
        const section = el.dataset.section;
        const id = el.dataset.id;
        await withBusy(el, async () => {
          try {
            const body = id ? { section, ids: [id] } : { section, all: true };
            const res = await api.post("/profile/verify", body);
            view.set({ profileData: res });
            toast("Marked verified.", "success");
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async saveQuickProfile(e, form, data, view) {
        const btn = form.querySelector("button[type=submit]");
        await withBusy(btn, async () => {
          try {
            const res = await api.put("/profile", data);
            view.set({ profileData: res, step: 4, error: null });
            await view.actions.loadPrefs(view);
          } catch (err) {
            view.set({ error: err });
          }
        });
      },
      async loadPrefs(view) {
        view.set({ prefsLoading: true, error: null });
        try {
          const prefs = await api.get("/preferences");
          view.set({ prefs, prefsLoading: false });
        } catch (err) {
          view.set({ prefsLoading: false, error: err });
        }
      },
      async savePrefs(e, form, data, view) {
        const btn = form.querySelector("button[type=submit]");
        await withBusy(btn, async () => {
          try {
            const saved = await api.put("/preferences", data);
            view.set({ prefs: saved, step: 5, error: null });
            await view.actions.loadAuto(view);
          } catch (err) {
            view.set({ error: err });
          }
        });
      },
      async loadAuto(view) {
        view.set({ autoLoading: true, error: null });
        try {
          const res = await api.get("/automation/settings");
          view.set({ auto: res, autoLimits: res.plan_limits || null, autoLoading: false });
        } catch (err) {
          view.set({ autoLoading: false, error: err });
        }
      },
      selectMode(e, el, view) {
        const mode = el.dataset.value;
        view.set({ auto: { ...(view.state.auto || {}), apply_mode: mode }, error: null });
      },
      toggleAck(e, el, view) {
        view.set({ ackAuto: !!el.checked });
      },
      async finish(e, form, data, view) {
        const mode = view.state.auto?.apply_mode || data.apply_mode || "approval";
        if (mode === "auto" && !view.state.ackAuto) {
          view.set({ error: { message: "Check the acknowledgment box to enable Auto mode, or choose Approval / Manual mode." } });
          return;
        }
        const btn = form.querySelector("button[type=submit]");
        await withBusy(btn, async () => {
          try {
            const payload = {
              discovery_enabled: !!data.discovery_enabled,
              discovery_interval_minutes: data.discovery_interval_minutes || 120,
              apply_mode: mode,
              auto_queue_min_score: data.auto_queue_min_score ?? 75,
              daily_application_cap: data.daily_application_cap ?? 10,
              daily_digest: !!data.daily_digest,
            };
            if (mode === "auto") payload.acknowledge_auto_apply = true;
            await api.put("/automation/settings", payload);
            const me = await api.patch("/auth/me", { onboarding_completed: true });
            const nextUser = me?.user || me;
            store.set({ user: { ...(store.get().user || {}), ...nextUser, onboarding_completed: true } });
            sessionStorage.removeItem("cb-skip-onboarding");
            toast("CareerBunker is configured and ready.", "success");
            refreshCounts();
            navigate("/app", { replace: true });
          } catch (err) {
            view.set({ error: err });
          }
        });
      },
      async goStep(e, el, view) {
        const target = Number(el.dataset.value);
        if (target === 3 && !view.state.profileData) await view.actions.loadProfile(view);
        if (target === 4 && !view.state.prefs) await view.actions.loadPrefs(view);
        if (target === 5 && !view.state.auto) await view.actions.loadAuto(view);
        view.set({ step: target, error: null });
      },
    },
  };
}

function renderStep1(s) {
  return html`
    <div class="ob-step-head">
      <div class="designation">STEP 01 · SEED DOSSIER</div>
      <h1>Import your resume</h1>
      <p class="muted">Upload a PDF, DOCX, TXT, or Markdown resume (up to 10 MB) or paste raw text. Everything extracted is stored as <strong>unverified</strong> until you confirm it.</p>
    </div>
    <div class="segmented" style="width:fit-content">
      <button type="button" class="${cx(s.importMode === "file" && "active")}" data-action="setImportMode" data-value="file">Upload file</button>
      <button type="button" class="${cx(s.importMode === "text" && "active")}" data-action="setImportMode" data-value="text">Paste text</button>
    </div>
    ${s.importing
      ? html`<div class="loading-block"><span class="scanline"></span><span class="mono muted">PARSING RESUME…</span></div>`
      : s.importMode === "file"
        ? html`<label class="dropzone" tabindex="0">
            ${icon("upload", { size: 30 })}
            <strong style="color:var(--text)">Drop your resume here or click to browse</strong>
            <span class="small">Supported: .pdf, .docx, .txt, .md · Max 10 MB</span>
            <input type="file" accept=".pdf,.docx,.txt,.md,application/pdf,text/plain" class="sr-only" data-change="pickFile" />
          </label>`
        : html`<div class="stack">
            <label class="field">
              <span class="field-label">Resume text</span>
              <textarea rows="10" placeholder="Paste your full resume text here…" data-input="updatePaste" data-debounce="0">${s.pasteText}</textarea>
            </label>
            <div class="row-end">
              <button type="button" class="btn btn-primary" data-action="importText">${icon("wand", { size: 15 })} Parse resume text</button>
            </div>
          </div>`}
    <div class="ob-footer">
      <span class="tiny mono muted">Never fabricates employers, titles, or dates.</span>
      <button type="button" class="btn btn-secondary" data-action="startManual">Continue without resume ${icon("arrowRight", { size: 15 })}</button>
    </div>`;
}

function renderStep2(s) {
  const p = s.parsed || EMPTY_PARSED();
  return html`
    <div class="ob-step-head">
      <div class="row-between row-wrap">
        <div class="designation">STEP 02 · REVIEW IMPORT (${(s.engine || "local").toUpperCase()})</div>
        ${verifyFlag(false)}
      </div>
      <h1>Review & edit parsed resume</h1>
      <p class="muted">Fix any parsing quirks before applying to your dossier. All imported entries start flagged <strong>UNVERIFIED</strong>.</p>
    </div>
    ${s.warnings?.length ? html`<div class="callout callout-warning">${icon("alert", { size: 16 })}<div><strong>Parser notes</strong><ul class="err-fields">${s.warnings.map((w) => html`<li>${w}</li>`)}</ul></div></div>` : ""}
    <div class="form-grid">
      <label class="field"><span class="field-label">Full name</span><input value="${p.full_name || ""}" data-path="full_name" data-input="bindParsed" /></label>
      <label class="field"><span class="field-label">Headline</span><input value="${p.headline || ""}" data-path="headline" data-input="bindParsed" placeholder="e.g. Senior Backend Engineer" /></label>
      <label class="field"><span class="field-label">Email</span><input type="email" value="${p.email || ""}" data-path="email" data-input="bindParsed" /></label>
      <label class="field"><span class="field-label">Phone</span><input value="${p.phone || ""}" data-path="phone" data-input="bindParsed" /></label>
      <label class="field"><span class="field-label">Location</span><input value="${p.location || ""}" data-path="location" data-input="bindParsed" /></label>
      <label class="field"><span class="field-label">Years experience</span><input type="number" step="0.5" min="0" value="${p.years_experience ?? ""}" data-path="years_experience" data-kind="number" data-input="bindParsed" /></label>
      <label class="field full"><span class="field-label">Summary</span><textarea rows="3" data-path="summary" data-input="bindParsed">${p.summary || ""}</textarea></label>
    </div>

    <div class="ob-review-group">
      <div class="row-between">
        <strong>Experiences (${p.experiences?.length || 0})</strong>
        <button type="button" class="btn btn-secondary btn-xs" data-action="addParsedExp">${icon("plus", { size: 13 })} Add</button>
      </div>
      ${(p.experiences || []).map((exp, i) => html`<div class="ob-review-item" data-key="exp-${i}">
        <div class="grow stack-sm">
          <div class="form-grid">
            <label class="field"><span class="field-label">Title</span><input value="${exp.title || ""}" data-path="experiences.${i}.title" data-input="bindParsed" /></label>
            <label class="field"><span class="field-label">Company</span><input value="${exp.company || ""}" data-path="experiences.${i}.company" data-input="bindParsed" /></label>
          </div>
          <label class="field"><span class="field-label">Highlights (one per line)</span><textarea rows="2" data-path="experiences.${i}.highlights" data-kind="lines" data-input="bindParsed">${linesText(exp.highlights)}</textarea></label>
        </div>
        <button type="button" class="icon-btn sm" data-action="removeParsedItem" data-section="experiences" data-index="${i}" aria-label="Remove experience">${icon("trash", { size: 15 })}</button>
      </div>`)}
    </div>

    <div class="ob-review-group">
      <strong>Skills (${p.skills?.length || 0})</strong>
      <label class="field">
        <span class="field-help">Comma-separated list</span>
        <textarea rows="2" data-input="bindParsedSkills">${listText((p.skills || []).map((sk) => sk.name))}</textarea>
      </label>
    </div>

    <div class="ob-review-group">
      <strong>Education (${p.educations?.length || 0}) · Projects (${p.projects?.length || 0}) · Certifications (${p.certifications?.length || 0})</strong>
      <p class="tiny muted" style="margin:0">These entries will be saved to your profile as unverified and can be edited in full on the Candidate Profile page.</p>
    </div>

    <div class="form-grid">
      <label class="field">
        <span class="field-label">Import mode</span>
        <select data-change="setApplyOption" data-key="applyMode">
          <option value="merge" ${attr("selected", s.applyMode === "merge")}>Merge into existing profile</option>
          <option value="replace" ${attr("selected", s.applyMode === "replace")}>Replace existing profile sections</option>
        </select>
      </label>
      <label class="toggle-row" style="border:0;padding-top:20px">
        <span class="toggle-text"><span class="toggle-label">Create base resume</span><span class="field-help">Build your first editable resume</span></span>
        <span class="switch"><input type="checkbox" ${attr("checked", s.createResume)} data-change="setApplyOption" data-key="createResume" /><i></i></span>
      </label>
    </div>

    <div class="ob-footer">
      <button type="button" class="btn btn-ghost" data-action="goStep" data-value="1">${icon("chevronLeft", { size: 15 })} Back</button>
      <button type="button" class="btn btn-primary" data-action="applyImport">Apply to dossier & continue ${icon("arrowRight", { size: 15 })}</button>
    </div>`;
}

function renderStep3(s) {
  if (s.profileLoading) return html`<div class="loading-block"><span class="scanline"></span><span class="mono muted">LOADING DOSSIER…</span></div>`;
  const pd = s.profileData || { profile: {}, completeness: { score: 0, unverified_count: 0 } };
  const pr = pd.profile || {};
  const unvCount = pd.completeness?.unverified_count ?? 0;
  const exps = pd.experiences || [];
  const edus = pd.educations || [];
  const skills = pd.skills || [];
  return html`
    <div class="ob-step-head">
      <div class="row-between row-wrap">
        <div class="designation">STEP 03 · VERIFICATION GATE</div>
        <button type="button" class="btn btn-success btn-sm" data-action="verifyAll">${icon("checkCircle", { size: 15 })} Verify all facts</button>
      </div>
      <h1>Verify key facts</h1>
      <p class="muted">Automated submission requires verified facts. Confirm your contact info, work authorization, and imported entries below.</p>
    </div>
    <div class="row-between">
      <span class="small muted">Completeness: <strong class="mono">${pd.completeness?.score ?? 0}%</strong></span>
      <span class="small mono ${unvCount ? "warning" : "success"}">${unvCount} unverified item${unvCount === 1 ? "" : "s"}</span>
    </div>
    ${progressBar(pd.completeness?.score ?? 0, { tone: unvCount ? "warning" : "success" })}

    ${when(exps.length || edus.length || skills.length, () => html`<div class="ob-review-group">
      ${exps.length ? html`<div class="row-between">
        <span class="small"><strong>Experiences</strong> · ${exps.filter((x) => !x.verified).length} unverified</span>
        ${exps.some((x) => !x.verified) ? html`<button type="button" class="btn btn-secondary btn-xs" data-action="verifySection" data-section="experiences">Verify all</button>` : verifyFlag(true)}
      </div>` : ""}
      ${edus.length ? html`<div class="row-between">
        <span class="small"><strong>Education</strong> · ${edus.filter((x) => !x.verified).length} unverified</span>
        ${edus.some((x) => !x.verified) ? html`<button type="button" class="btn btn-secondary btn-xs" data-action="verifySection" data-section="educations">Verify all</button>` : verifyFlag(true)}
      </div>` : ""}
      ${skills.length ? html`<div class="row-between">
        <span class="small"><strong>Skills</strong> · ${skills.filter((x) => !x.verified).length} unverified</span>
        ${skills.some((x) => !x.verified) ? html`<button type="button" class="btn btn-secondary btn-xs" data-action="verifySection" data-section="skills">Verify all</button>` : verifyFlag(true)}
      </div>` : ""}
    </div>`)}

    <form data-submit="saveQuickProfile" class="stack">
      <div class="form-grid">
        ${field({ label: "Full name", name: "full_name", value: pr.full_name || user?.full_name || "" })}
        ${field({ label: "Headline", name: "headline", value: pr.headline || "", placeholder: "e.g. Full-Stack Engineer" })}
        ${field({ label: "Phone", name: "phone", value: pr.phone || "" })}
        ${field({ label: "Location", name: "location", value: pr.location || "", placeholder: "City, Country" })}
        ${yesNo({ label: "Requires visa sponsorship?", name: "requires_sponsorship", value: pr.requires_sponsorship })}
        ${yesNo({ label: "Willing to relocate?", name: "willing_to_relocate", value: pr.willing_to_relocate })}
        ${field({ label: "Availability", name: "availability", value: pr.availability || "", placeholder: "e.g. Immediately / 2 weeks notice" })}
        ${field({ label: "Salary expectation (min)", name: "salary_expectation_min", type: "number", dataType: "number", value: pr.salary_expectation_min ?? "" })}
      </div>
      <div class="ob-footer">
        <button type="button" class="btn btn-ghost" data-action="goStep" data-value="2">${icon("chevronLeft", { size: 15 })} Back</button>
        <button type="submit" class="btn btn-primary">Save & set preferences ${icon("arrowRight", { size: 15 })}</button>
      </div>
    </form>`;
}

function renderStep4(s) {
  if (s.prefsLoading || !s.prefs) return html`<div class="loading-block"><span class="scanline"></span><span class="mono muted">LOADING PREFERENCES…</span></div>`;
  const p = s.prefs;
  return html`
    <div class="ob-step-head">
      <div class="designation">STEP 04 · TARGETING</div>
      <h1>Set job preferences</h1>
      <p class="muted">Used by the matcher to score and surface the best roles from every discovery scan.</p>
    </div>
    <form data-submit="savePrefs" class="stack">
      <div class="form-grid">
        ${listField({ label: "Target job titles", name: "target_titles", values: p.target_titles, placeholder: "Backend Engineer, Platform Engineer" })}
        ${listField({ label: "Must-have keywords / skills", name: "keywords", values: p.keywords, placeholder: "Python, PostgreSQL, FastAPI" })}
        ${listField({ label: "Preferred locations", name: "locations", values: p.locations, placeholder: "Remote, Europe, US" })}
        ${listField({ label: "Excluded keywords", name: "excluded_keywords", values: p.excluded_keywords, placeholder: "Intern, Sales" })}
        ${select({ label: "Remote preference", name: "remote_preference", value: p.remote_preference || "remote", options: [{ value: "remote", label: "Remote only" }, { value: "hybrid", label: "Hybrid" }, { value: "onsite", label: "On-site" }, { value: "any", label: "Any" }] })}
        ${field({ label: "Minimum salary", name: "min_salary", type: "number", dataType: "number", value: p.min_salary ?? "" })}
        ${field({ label: "Currency", name: "salary_currency", value: p.salary_currency || "USD" })}
        ${field({ label: "Minimum match score (0–100)", name: "min_match_score", type: "number", dataType: "number", min: 0, max: 100, value: p.min_match_score ?? 55 })}
      </div>
      <div class="ob-footer">
        <button type="button" class="btn btn-ghost" data-action="goStep" data-value="3">${icon("chevronLeft", { size: 15 })} Back</button>
        <button type="submit" class="btn btn-primary">Save & configure automation ${icon("arrowRight", { size: 15 })}</button>
      </div>
    </form>`;
}

function renderStep5(s) {
  if (s.autoLoading || !s.auto) return html`<div class="loading-block"><span class="scanline"></span><span class="mono muted">LOADING AUTOMATION…</span></div>`;
  const a = s.auto;
  const lim = s.autoLimits || {};
  const mode = a.apply_mode || "approval";
  const modes = [
    { key: "manual", title: "Manual", desc: "Discover and score roles automatically. You prepare and submit every application yourself." },
    { key: "approval", title: "Approval (Recommended)", desc: "Prepares packets and tailored drafts into your Approval Queue. Nothing sends until you approve." },
    { key: "auto", title: "Auto (Email/Webhook)", desc: "Only dispatches via your SMTP/webhook when 0 verification issues remain and score clears threshold." },
  ];
  return html`
    <div class="ob-step-head">
      <div class="designation">STEP 05 · AUTOPILOT</div>
      <h1>Choose automation mode</h1>
      <p class="muted">You can pause discovery, change caps, or switch modes anytime from Automation settings.</p>
    </div>
    <form data-submit="finish" class="stack">
      <div class="ob-mode-grid" role="radiogroup" aria-label="Application mode">
        ${modes.map((m) => html`<button type="button" class="${cx("mode-card", mode === m.key && "active")}" data-action="selectMode" data-value="${m.key}" role="radio" aria-checked="${mode === m.key}">
          <strong>${m.title}</strong>
          <span>${m.desc}</span>
        </button>`)}
      </div>
      <input type="hidden" name="apply_mode" value="${mode}" />
      ${mode === "auto" ? html`<label class="callout callout-warning" style="cursor:pointer">
        <input type="checkbox" ${attr("checked", s.ackAuto)} data-change="toggleAck" style="margin-top:2px" />
        <div><strong>I acknowledge auto-apply behavior.</strong> Automated submission will only run via my configured SMTP/webhook when zero verification issues remain, match score meets threshold, and daily caps are not exceeded.</div>
      </label>` : ""}
      <div class="form-grid-3">
        ${field({ label: `Scan interval (min ${lim.min_discovery_interval_minutes || 15}m)`, name: "discovery_interval_minutes", type: "number", dataType: "number", min: lim.min_discovery_interval_minutes || 15, value: a.discovery_interval_minutes ?? 120 })}
        ${field({ label: "Auto-queue min score", name: "auto_queue_min_score", type: "number", dataType: "number", min: 0, max: 100, value: a.auto_queue_min_score ?? 75 })}
        ${field({ label: `Daily cap (max ${lim.applications_per_day || 100})`, name: "daily_application_cap", type: "number", dataType: "number", min: 1, max: lim.applications_per_day || 100, value: a.daily_application_cap ?? 10 })}
      </div>
      <div>
        ${toggle({ label: "Enable 24/7 job discovery", name: "discovery_enabled", checked: a.discovery_enabled !== false, help: "Background worker scans connected sources on your interval." })}
        ${toggle({ label: "Daily digest notification", name: "daily_digest", checked: a.daily_digest !== false, help: "Summary of new top matches and pending approvals." })}
      </div>
      <div class="ob-footer">
        <button type="button" class="btn btn-ghost" data-action="goStep" data-value="4">${icon("chevronLeft", { size: 15 })} Back</button>
        <button type="submit" class="btn btn-primary btn-lg">Launch command center ${icon("arrowRight", { size: 16 })}</button>
      </div>
    </form>`;
}
