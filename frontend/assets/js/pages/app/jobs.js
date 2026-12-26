// Job Discovery / Recommended / Saved shared view (/app/discovery, /app/recommended, /app/saved).
import { api } from "../../lib/api.js";
import { attr, cx, html, when } from "../../lib/dom.js";
import { num, salaryRange, timeAgo, titleCase } from "../../lib/format.js";
import { setQuery } from "../../lib/router.js";
import { notifyError, openModal, toast } from "../../lib/ui.js";
import { refreshCounts } from "../../main.js";
import { icon } from "../../components/icons.js";
import {
  chips, companyLogo, emptyState, errorState, field, loading,
  pageHeader, pagination, priorityBadge, scoreGauge, select, statusBadge, textarea,
} from "../../components/widgets.js";
import { errorCallout, withBusy } from "../_kit.js";

const VIEW_META = {
  discovery: { code: "RADAR-01 · DISCOVERY", title: "Job Discovery", desc: "All active postings pulled from your connected APIs, feeds, ATS boards, and imports." },
  recommended: { code: "RADAR-02 · RECOMMENDED", title: "Recommended Jobs", desc: "High-fit new and viewed roles clearing your minimum match score threshold." },
  saved: { code: "RADAR-03 · SAVED", title: "Saved & Shortlisted", desc: "Roles bookmarked or shortlisted for preparation and application review." },
};

function openImportModal(onImported) {
  const modalView = {
    state: { mode: "url", error: null },
    render: (s) => html`<form data-submit="submit" class="stack" novalidate>
      <div class="segmented" style="width:fit-content">
        <button type="button" class="${cx(s.mode === "url" && "active")}" data-action="setMode" data-value="url">Import by URL</button>
        <button type="button" class="${cx(s.mode === "manual" && "active")}" data-action="setMode" data-value="manual">Manual entry</button>
      </div>
      ${s.mode === "url"
        ? html`
          <p class="small muted" style="margin:0">Paste a public job posting URL or Greenhouse, Lever, or Ashby board link. If the site blocks fetching, switch to Manual entry.</p>
          ${field({ label: "Job posting URL", name: "url", type: "url", required: true, placeholder: "https://boards.greenhouse.io/company/jobs/12345" })}`
        : html`
          <div class="form-grid">
            ${field({ label: "Job title", name: "title", required: true, placeholder: "Senior Software Engineer" })}
            ${field({ label: "Company", name: "company", required: true, placeholder: "Company name" })}
            ${field({ label: "Posting URL", name: "url", type: "url", required: true, placeholder: "https://..." })}
            ${field({ label: "Apply URL", name: "apply_url", type: "url", placeholder: "Optional direct apply link" })}
            ${field({ label: "Location", name: "location", placeholder: "Remote / City, Country" })}
            ${select({ label: "Remote type", name: "remote_type", value: "remote", options: ["remote", "hybrid", "onsite", "unknown"] })}
            ${field({ label: "Apply email", name: "apply_email", type: "email", placeholder: "jobs@company.com" })}
            ${field({ label: "Min salary", name: "salary_min", type: "number", dataType: "number" })}
            ${field({ label: "Max salary", name: "salary_max", type: "number", dataType: "number" })}
            ${textarea({ label: "Description", name: "description", rows: 5, required: true, cls: "full", placeholder: "Paste the job description for accurate match scoring…" })}
          </div>`}
      ${errorCallout(s.error)}
      <footer class="modal-foot">
        <button type="button" class="btn btn-ghost" data-action="cancel">Cancel</button>
        <button type="submit" class="btn btn-primary">${icon("plus", { size: 15 })} Import job</button>
      </footer>
    </form>`,
    actions: {
      setMode(e, el, v) { v.set({ mode: el.dataset.value, error: null }); },
      cancel(e, el, v) { v.close(undefined); },
      async submit(e, form, data, v) {
        v.set({ error: null });
        const payload = v.state.mode === "url" ? { url: String(data.url || "").trim() } : data;
        if (v.state.mode === "url" && !payload.url) {
          v.set({ error: { message: "Enter a job posting URL." } });
          return;
        }
        if (v.state.mode === "manual" && (!data.title || !data.company || !data.url || !data.description)) {
          v.set({ error: { message: "Title, company, URL, and description are required." } });
          return;
        }
        const btn = form.querySelector("button[type=submit]");
        await withBusy(btn, async () => {
          try {
            const uj = await api.post("/jobs/import", payload);
            toast("Job imported and scored.", "success");
            v.close(uj);
            onImported?.(uj);
          } catch (err) {
            v.set({ error: err });
          }
        });
      },
    },
  };
  return openModal({ title: "Import Job", subtitle: "Add a specific posting from a public URL, ATS link, or manual description.", size: "md", view: modalView });
}

export default function jobs({ query, meta, navigate }) {
  const viewKey = meta?.view || "discovery";
  const vm = VIEW_META[viewKey] || VIEW_META.discovery;
  const initialFilters = {
    q: query?.q || "",
    source: query?.source || "",
    remote: query?.remote || "",
    min_score: query?.min_score || "",
    status: query?.status || "",
    priority: query?.priority || "",
    label: query?.label || "",
    posted_within: query?.posted_within || "",
    sort: query?.sort || (viewKey === "recommended" ? "score" : "newest"),
    page: Number(query?.page || 1),
  };

  return {
    state: {
      viewKey,
      filters: initialFilters,
      data: null,
      facets: null,
      loading: true,
      error: null,
      selected: new Set(),
    },
    async init(view) {
      await Promise.all([view.actions.load(view), view.actions.loadFacets(view)]);
    },
    render(s) {
      const f = s.filters;
      const items = s.data?.items || [];
      const facets = s.facets || {};
      const selCount = s.selected.size;
      const allChecked = items.length > 0 && items.every((it) => s.selected.has(it.id));

      return html`
        ${pageHeader({
          code: vm.code,
          title: vm.title,
          description: vm.desc,
          actions: html`
            <button type="button" class="btn btn-secondary btn-sm" data-action="reload">${icon("refresh", { size: 15 })} Refresh</button>
            <button type="button" class="btn btn-primary btn-sm" data-action="openImport">${icon("plus", { size: 15 })} Import job</button>
          `,
        })}

        ${(facets.sources?.length || facets.counts) ? html`<div class="job-facet-strip">
          <button type="button" class="${cx("job-facet-btn", !f.source && "active")}" data-action="pickSource" data-value="">All sources <b>${num(s.data?.total ?? facets.counts?.new ?? 0)}</b></button>
          ${(facets.sources || []).slice(0, 10).map((src) => html`<button type="button" class="${cx("job-facet-btn", f.source === src.key && "active")}" data-action="pickSource" data-value="${src.key}">${src.name || src.key} <b>${src.count}</b></button>`)}
        </div>` : ""}

        <div class="filters">
          <label class="search-input">
            ${icon("search", { size: 15 })}
            <input type="search" placeholder="Search title, company, skills…" value="${f.q}" data-input="search" aria-label="Search jobs" />
          </label>
          <select aria-label="Remote filter" data-change="filter" data-key="remote">
            <option value="" ${attr("selected", !f.remote)}>All locations</option>
            <option value="remote" ${attr("selected", f.remote === "remote")}>Remote</option>
            <option value="hybrid" ${attr("selected", f.remote === "hybrid")}>Hybrid</option>
            <option value="onsite" ${attr("selected", f.remote === "onsite")}>On-site</option>
          </select>
          <select aria-label="Minimum score" data-change="filter" data-key="min_score">
            <option value="" ${attr("selected", !f.min_score)}>Any score</option>
            <option value="85" ${attr("selected", f.min_score === "85")}>85+ elite</option>
            <option value="70" ${attr("selected", f.min_score === "70")}>70+ strong</option>
            <option value="55" ${attr("selected", f.min_score === "55")}>55+ fair</option>
          </select>
          <select aria-label="Posted within" data-change="filter" data-key="posted_within">
            <option value="" ${attr("selected", !f.posted_within)}>Any time</option>
            <option value="1" ${attr("selected", f.posted_within === "1")}>Last 24h</option>
            <option value="3" ${attr("selected", f.posted_within === "3")}>Last 3 days</option>
            <option value="7" ${attr("selected", f.posted_within === "7")}>Last 7 days</option>
            <option value="30" ${attr("selected", f.posted_within === "30")}>Last 30 days</option>
          </select>
          <select aria-label="Priority" data-change="filter" data-key="priority">
            <option value="" ${attr("selected", !f.priority)}>Any priority</option>
            <option value="urgent" ${attr("selected", f.priority === "urgent")}>Urgent</option>
            <option value="high" ${attr("selected", f.priority === "high")}>High</option>
            <option value="normal" ${attr("selected", f.priority === "normal")}>Normal</option>
            <option value="low" ${attr("selected", f.priority === "low")}>Low</option>
          </select>
          ${facets.labels?.length ? html`<select aria-label="Label" data-change="filter" data-key="label">
            <option value="" ${attr("selected", !f.label)}>Any label</option>
            ${facets.labels.map((lb) => html`<option value="${lb}" ${attr("selected", f.label === lb)}>${lb}</option>`)}
          </select>` : ""}
          <select aria-label="Sort by" data-change="filter" data-key="sort">
            <option value="score" ${attr("selected", f.sort === "score")}>Sort: Match score</option>
            <option value="newest" ${attr("selected", f.sort === "newest")}>Sort: Discovered</option>
            <option value="posted" ${attr("selected", f.sort === "posted")}>Sort: Posted date</option>
            <option value="company" ${attr("selected", f.sort === "company")}>Sort: Company</option>
          </select>
          ${(f.q || f.source || f.remote || f.min_score || f.priority || f.label || f.posted_within) ? html`<button type="button" class="btn btn-ghost btn-sm" data-action="clearFilters">${icon("x", { size: 14 })} Clear</button>` : ""}
        </div>

        ${when(selCount > 0, () => html`<div class="bulk-bar" role="region" aria-label="Bulk actions">
          <strong class="mono small">${selCount} selected</strong>
          <div class="row" style="gap:6px;flex-wrap:wrap">
            <button type="button" class="btn btn-secondary btn-xs" data-action="bulk" data-bulk="save">${icon("bookmark", { size: 13 })} Save</button>
            <button type="button" class="btn btn-secondary btn-xs" data-action="bulk" data-bulk="shortlist">${icon("star", { size: 13 })} Shortlist</button>
            <button type="button" class="btn btn-primary btn-xs" data-action="bulk" data-bulk="queue">${icon("queue", { size: 13 })} Queue apply</button>
            <button type="button" class="btn btn-danger btn-xs" data-action="bulk" data-bulk="dismiss">${icon("x", { size: 13 })} Dismiss</button>
          </div>
          <button type="button" class="btn btn-ghost btn-xs" style="margin-left:auto" data-action="clearSelection">Deselect</button>
        </div>`)}

        ${s.loading
          ? loading("Scanning jobs")
          : s.error
            ? errorState(s.error, "reload")
            : items.length
              ? html`
                <div class="row-between mb-2">
                  <label class="check-row small muted">
                    <input type="checkbox" ${attr("checked", allChecked)} data-change="toggleAll" />
                    <span>Select page (${items.length})</span>
                  </label>
                  <span class="tiny mono muted">${num(s.data.total)} match${s.data.total === 1 ? "" : "es"}</span>
                </div>
                <div class="job-list">
                  ${items.map((uj) => renderJobCard(uj, s.selected.has(uj.id)))}
                </div>
                ${pagination(s.data, "page")}`
              : emptyState({
                iconName: viewKey === "saved" ? "bookmark" : "radar",
                title: viewKey === "saved" ? "No saved jobs yet" : "No jobs match these filters",
                message: viewKey === "saved"
                  ? "Bookmark or shortlist roles from Job Discovery to prepare applications later."
                  : "Adjust filters, import a posting URL, or trigger a discovery scan from Automation.",
                action: html`<button type="button" class="btn btn-secondary btn-sm" data-action="openImport">${icon("plus", { size: 14 })} Import job</button><a class="btn btn-primary btn-sm" href="/app/connections">Manage sources</a>`,
              })}
      `;
    },
    actions: {
      async load(view) {
        view.set({ loading: !view.state.data, error: null });
        const f = view.state.filters;
        try {
          const data = await api.get("/jobs", { view: view.state.viewKey, ...f });
          view.set({ data, loading: false, error: null });
        } catch (err) {
          view.set({ loading: false, error: err });
        }
      },
      async loadFacets(view) {
        try {
          const facets = await api.get("/jobs/facets");
          view.set({ facets });
        } catch { /* non-critical */ }
      },
      reload(e, el, view) {
        view.actions.load(view);
        view.actions.loadFacets(view);
      },
      applyFilters(patch, view) {
        const next = { ...view.state.filters, ...patch, page: patch.page ?? 1 };
        view.state.filters = next;
        view.state.selected = new Set();
        setQuery({ q: next.q, source: next.source, remote: next.remote, min_score: next.min_score, priority: next.priority, label: next.label, posted_within: next.posted_within, sort: next.sort, page: next.page > 1 ? next.page : "" });
        view.actions.load(view);
      },
      search(e, el, view) {
        view.actions.applyFilters({ q: el.value.trim() }, view);
      },
      filter(e, el, view) {
        view.actions.applyFilters({ [el.dataset.key]: el.value }, view);
      },
      pickSource(e, el, view) {
        view.actions.applyFilters({ source: el.dataset.value }, view);
      },
      clearFilters(e, el, view) {
        view.actions.applyFilters({ q: "", source: "", remote: "", min_score: "", status: "", priority: "", label: "", posted_within: "", sort: view.state.viewKey === "recommended" ? "score" : "newest" }, view);
      },
      page(e, el, view) {
        const p = Number(el.dataset.value);
        if (!p || p < 1) return;
        view.actions.applyFilters({ page: p }, view);
        window.scrollTo({ top: 0, behavior: "smooth" });
      },
      toggleSelect(e, el, view) {
        const id = el.dataset.id;
        if (el.checked) view.state.selected.add(id);
        else view.state.selected.delete(id);
        view.update();
      },
      toggleAll(e, el, view) {
        const items = view.state.data?.items || [];
        if (el.checked) items.forEach((it) => view.state.selected.add(it.id));
        else view.state.selected.clear();
        view.update();
      },
      clearSelection(e, el, view) {
        view.state.selected.clear();
        view.update();
      },
      async quickStatus(e, el, view) {
        const id = el.dataset.id;
        const status = el.dataset.status;
        await withBusy(el, async () => {
          try {
            const updated = await api.patch(`/jobs/${id}`, { status });
            const items = (view.state.data?.items || []).map((it) => (it.id === id ? updated : it));
            view.set({ data: { ...view.state.data, items } });
            toast(`Marked ${titleCase(status)}.`, "success");
            view.actions.loadFacets(view);
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async quickQueue(e, el, view) {
        const id = el.dataset.id;
        await withBusy(el, async () => {
          try {
            await api.post("/jobs/bulk", { ids: [id], action: "queue" });
            toast("Added to Application Queue.", "success", {
              action: { label: "Open queue", onClick: () => navigate("/app/queue") },
            });
            refreshCounts();
            view.actions.load(view);
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async bulk(e, el, view) {
        const ids = Array.from(view.state.selected);
        const action = el.dataset.bulk;
        if (!ids.length) return;
        await withBusy(el, async () => {
          try {
            const res = await api.post("/jobs/bulk", { ids, action });
            toast(`Updated ${res.updated ?? ids.length} job(s).`, "success");
            view.state.selected.clear();
            refreshCounts();
            view.actions.load(view);
            view.actions.loadFacets(view);
          } catch (err) {
            notifyError(err);
          }
        });
      },
      openImport(e, el, view) {
        openImportModal((uj) => {
          view.actions.load(view);
          view.actions.loadFacets(view);
          if (uj?.id) toast("Opening imported job…", "info", { action: { label: "View", onClick: () => navigate(`/app/jobs/${uj.id}`) } });
        });
      },
    },
  };
}

function renderJobCard(uj, selected) {
  const j = uj.job || {};
  const sal = salaryRange(j.salary_min, j.salary_max, j.salary_currency);
  const reasons = (uj.match_reasons || []).slice(0, 2);
  const gaps = (uj.match_gaps || []).slice(0, 1);
  return html`<article class="${cx("job-card", uj.status === "new" && "is-new", selected && "selected")}" data-key="${uj.id}">
    <div class="job-card-left">
      <div class="job-select-wrap">
        <input type="checkbox" ${attr("checked", selected)} data-change="toggleSelect" data-id="${uj.id}" aria-label="Select ${j.title || "job"}" />
      </div>
      ${companyLogo(j.company, j.company_logo, 42)}
    </div>

    <div style="min-width:0">
      <div class="row row-wrap" style="gap:8px">
        <h3 class="job-card-title"><a href="/app/jobs/${uj.id}">${j.title || "Untitled role"}</a></h3>
        ${statusBadge(uj.status)}
        ${priorityBadge(uj.priority)}
      </div>
      <div class="job-card-meta">
        <span>${icon("building", { size: 13 })} ${j.company || "Unknown company"}</span>
        ${j.location ? html`<span>${icon("map", { size: 13 })} ${j.location}</span>` : ""}
        ${j.remote_type && j.remote_type !== "unknown" ? html`<span>${icon("globe", { size: 13 })} ${titleCase(j.remote_type)}</span>` : ""}
        ${sal ? html`<span>${icon("dollar", { size: 13 })} ${sal}</span>` : ""}
        <span>${icon("clock", { size: 13 })} ${timeAgo(j.posted_at || uj.created_at)}</span>
        <span class="source-tag">${j.source_name || j.source || uj.discovered_via || ""}</span>
      </div>
      ${(reasons.length || gaps.length) ? html`<ul class="job-bullets">
        ${reasons.map((r) => html`<li class="reason">${icon("check", { size: 12 })}<span>${r}</span></li>`)}
        ${gaps.map((g) => html`<li class="gap">${icon("alert", { size: 12 })}<span>${g}</span></li>`)}
      </ul>` : ""}
      ${(j.tags?.length || uj.labels?.length) ? html`<div class="mt-2">${chips([...(uj.labels || []), ...(j.tags || [])], { max: 5 })}</div>` : ""}
    </div>

    <div class="job-card-side">
      ${scoreGauge(uj.match_score, { size: "md" })}
      <div class="job-card-actions">
        <button type="button" class="${cx("icon-btn sm", uj.status === "saved" && "on")}" data-action="quickStatus" data-id="${uj.id}" data-status="${uj.status === "saved" ? "viewed" : "saved"}" title="${uj.status === "saved" ? "Unsave" : "Save"}" aria-label="Save job">${icon("bookmark", { size: 16 })}</button>
        <button type="button" class="${cx("icon-btn sm", uj.status === "shortlisted" && "on")}" data-action="quickStatus" data-id="${uj.id}" data-status="${uj.status === "shortlisted" ? "saved" : "shortlisted"}" title="Shortlist" aria-label="Shortlist job">${icon("star", { size: 16 })}</button>
        <button type="button" class="icon-btn sm" data-action="quickQueue" data-id="${uj.id}" title="Queue application" aria-label="Queue application">${icon("queue", { size: 16 })}</button>
        <button type="button" class="icon-btn sm" data-action="quickStatus" data-id="${uj.id}" data-status="dismissed" title="Dismiss" aria-label="Dismiss job">${icon("x", { size: 16 })}</button>
      </div>
    </div>
  </article>`;
}
