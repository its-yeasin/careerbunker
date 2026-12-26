// Application Queue — human approval gate before submission.
import { api } from "../../lib/api.js";
import { attr, cx, html } from "../../lib/dom.js";
import { fromLocalInput, statusLabel, timeAgo, titleCase } from "../../lib/format.js";
import { confirmDialog, notifyError, openModal, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import { badge, companyLogo, emptyState, errorState, loading, pageHeader, scoreGauge, statusBadge, tabs } from "../../components/widgets.js";
import { refreshCounts } from "../../main.js";
import { APPLY_MODES, SUBMISSION_METHODS, appCompany, appTitle, callout, issueList, withBusy } from "../_ops.js";

const GROUPS = [
  { key: "pending_approval", title: "Awaiting approval", desc: "Prepared applications waiting for your sign-off. Zero-issue items can be approved individually or in bulk." },
  { key: "needs_manual_action", title: "Needs manual action", desc: "Blocked by missing/unverified data or requires handoff on the employer site." },
  { key: "approved", title: "Approved", desc: "Cleared for submission and queued for your configured delivery channel." },
  { key: "failed", title: "Failed", desc: "Submission hit an error. Review details, recheck, or finish via manual handoff." },
  { key: "draft", title: "Drafts", desc: "Incomplete packets still being prepared." },
];

const isReadyToApprove = (app) =>
  app.status === "pending_approval" && !(app.verification_issues && app.verification_issues.length);

function openMarkSubmittedModal(app) {
  return openModal({
    title: "Mark as submitted",
    subtitle: `${appCompany(app)} · ${appTitle(app)}`,
    size: "sm",
    view: {
      state: { saving: false, error: "" },
      render: (s) => html`<form data-submit="save" class="stack" novalidate>
        <p class="muted small">Record that you completed this application on the employer's site.</p>
        <label class="field">
          <span class="field-label">Submitted at</span>
          <input type="datetime-local" name="submitted_at" value="${new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16)}" />
        </label>
        <label class="field">
          <span class="field-label">Confirmation / reference ID</span>
          <input name="external_ref" maxlength="200" placeholder="Optional tracking number or email subject" />
        </label>
        ${s.error ? html`<p class="field-error" role="alert">${s.error}</p>` : ""}
        <footer class="modal-foot">
          <button type="button" class="btn btn-ghost" data-action="cancel">Cancel</button>
          <button type="submit" class="${cx("btn btn-primary", s.saving && "loading")}">${icon("checkCircle", { size: 15 })} Confirm submitted</button>
        </footer>
      </form>`,
      actions: {
        cancel(e, el, v) { v.close(null); },
        async save(e, form, data, v) {
          v.set({ saving: true, error: "" });
          try {
            const payload = {};
            const iso = fromLocalInput(data.submitted_at);
            if (iso) payload.submitted_at = iso;
            if (data.external_ref?.trim()) payload.external_ref = data.external_ref.trim();
            await api.post(`/applications/${app.id}/mark-submitted`, payload);
            v.close(true);
          } catch (err) {
            v.set({ saving: false, error: err.message || "Could not mark submitted." });
          }
        },
      },
    },
  });
}

function renderCard(app, selectedSet) {
  const issues = app.verification_issues || [];
  const hasIssues = issues.length > 0;
  const ready = isReadyToApprove(app);
  const canSelect = ready;
  const checked = selectedSet.has(app.id);
  const method = SUBMISSION_METHODS[app.submission_method] || { label: titleCase(app.submission_method || "handoff"), icon: "user" };
  const applyUrl = app.job?.apply_url || app.job?.url || app.job_url;

  return html`<article data-key="q-${app.id}" class="${cx(
    "queue-card",
    checked && "selected",
    app.status === "failed" ? "is-failed" : hasIssues ? "has-issues" : ready ? "is-ready" : "",
  )}">
    <div class="queue-card-lead">
      <input type="checkbox" class="queue-check"
        aria-label="${canSelect ? `Select ${appTitle(app)} at ${appCompany(app)}` : `Cannot bulk approve ${appTitle(app)} — resolve verification issues first`}"
        data-change="toggleSelect" data-id="${app.id}"
        ${attr("checked", checked)}
        ${attr("disabled", !canSelect)} />
      ${companyLogo(appCompany(app), app.job?.company_logo, 40)}
    </div>

    <div class="queue-card-main">
      <div>
        <div class="queue-card-title">
          <a href="/app/applications/${app.id}">${appTitle(app)}</a>
        </div>
        <div class="queue-card-meta">
          <span>${icon("building", { size: 13 })} ${appCompany(app)}</span>
          ${app.job?.location ? html`<span>${icon("map", { size: 13 })} ${app.job.location}</span>` : ""}
          ${app.job?.remote_type && app.job.remote_type !== "unknown" ? html`<span>${titleCase(app.job.remote_type)}</span>` : ""}
          ${app.source || app.job?.source ? html`<span class="source-tag">${app.source || app.job?.source}</span>` : ""}
          <span class="mono tiny">Updated ${timeAgo(app.updated_at || app.created_at)}</span>
        </div>
      </div>

      <div class="queue-docs">
        ${statusBadge(app.status)}
        ${badge(titleCase(app.mode || "manual"), app.mode === "auto" ? "warning" : app.mode === "approval" ? "info" : "neutral")}
        ${badge(html`${icon(method.icon, { size: 12 })} ${method.label}`, "outline")}
        ${app.resume
          ? html`<span class="queue-doc-pill">${icon("file", { size: 13 })} <a href="/app/resumes/${app.resume.id}">${app.resume.title}</a></span>`
          : html`<span class="queue-doc-pill missing">${icon("alert", { size: 13 })} No resume</span>`}
        ${app.cover_letter
          ? html`<span class="queue-doc-pill">${icon("mail", { size: 13 })} <a href="/app/cover-letters/${app.cover_letter.id}">${app.cover_letter.title}</a> ${badge(statusLabel(app.cover_letter.status), app.cover_letter.status === "approved" ? "success" : "warning")}</span>`
          : html`<span class="queue-doc-pill muted">${icon("mail", { size: 13 })} No cover letter</span>`}
      </div>

      ${app.last_error ? html`<div class="queue-error" role="alert">${icon("alert", { size: 14 })} <span>${app.last_error}</span></div>` : ""}
      ${hasIssues ? issueList(issues, app, { compact: true }) : ""}
    </div>

    <div class="queue-card-side">
      ${app.match_score !== null && app.match_score !== undefined
        ? scoreGauge(app.match_score, { size: "md" })
        : html`<span class="tiny mono muted">NO SCORE</span>`}

      <div class="queue-card-actions">
        <a class="btn btn-secondary btn-sm" href="/app/applications/${app.id}#packet">${icon("briefcase", { size: 14 })} Open packet</a>
        ${app.status === "pending_approval" ? html`
          <button type="button" class="btn btn-primary btn-sm" data-action="approve" data-id="${app.id}"
            ${attr("disabled", hasIssues)}
            title="${hasIssues ? "Resolve verification issues before approving" : "Approve and queue for submission"}">
            ${icon("check", { size: 14 })} Approve
          </button>` : ""}
        ${app.status === "needs_manual_action" || app.status === "approved" ? html`
          <button type="button" class="btn btn-success btn-sm" data-action="markSubmitted" data-id="${app.id}">
            ${icon("checkCircle", { size: 14 })} Mark submitted
          </button>` : ""}
        ${app.status === "failed" && !hasIssues ? html`
          <button type="button" class="btn btn-primary btn-sm" data-action="approve" data-id="${app.id}">
            ${icon("refresh", { size: 14 })} Retry
          </button>` : ""}
        <button type="button" class="btn btn-ghost btn-sm" data-action="recheck" data-id="${app.id}" title="Rerun verification gate">
          ${icon("refresh", { size: 14 })} Recheck
        </button>
        ${applyUrl ? html`<a class="icon-btn sm" href="${applyUrl}" target="_blank" rel="noopener noreferrer" title="Open employer application page" aria-label="Open employer site">${icon("external", { size: 14 })}</a>` : ""}
        <button type="button" class="btn btn-ghost btn-sm danger" data-action="reject" data-id="${app.id}" title="Withdraw / decline to apply">
          ${icon("x", { size: 14 })} Reject
        </button>
      </div>
    </div>
  </article>`;
}

export default function queuePage() {
  return {
    state: {
      loading: true,
      error: null,
      items: [],
      counts: {},
      automation: null,
      filter: "all",
      selected: [],
      bulkBusy: false,
    },

    async init(view) {
      await this.load(view);
    },

    async load(view) {
      view.set({ loading: !view.state.items.length, error: null });
      try {
        const [queue, automation] = await Promise.all([
          api.get("/applications/queue"),
          api.get("/automation/status").catch(() => null),
        ]);
        const items = queue.items || [];
        const readyIds = new Set(items.filter(isReadyToApprove).map((a) => a.id));
        const selected = view.state.selected.filter((id) => readyIds.has(id));
        view.set({ loading: false, items, counts: queue.counts || {}, automation, selected });
      } catch (err) {
        view.set({ loading: false, error: err });
      }
    },

    render(s) {
      const grouped = Object.fromEntries(GROUPS.map((g) => [g.key, []]));
      for (const item of s.items) {
        if (!grouped[item.status]) grouped[item.status] = [];
        grouped[item.status].push(item);
      }
      const readyItems = s.items.filter(isReadyToApprove);
      const selectedSet = new Set(s.selected);
      const activeMode = s.automation?.apply_mode || "approval";
      const totalIssues = s.items.filter((a) => (a.verification_issues || []).length > 0).length;

      const tabItems = [
        { key: "all", label: "All", count: s.items.length },
        ...GROUPS.map((g) => ({ key: g.key, label: g.title, count: s.counts[g.key] ?? grouped[g.key].length })),
      ];
      const visibleGroups = s.filter === "all"
        ? GROUPS.filter((g) => grouped[g.key].length > 0)
        : GROUPS.filter((g) => g.key === s.filter);

      return html`<div>
        ${pageHeader({
          code: "OPS-01 · VERIFICATION GATE",
          title: "Application Queue",
          description: "Review prepared application packets, clear verification checks, and approve what goes out. Nothing submits with unverified facts.",
          actions: html`
            <button type="button" class="btn btn-secondary" data-action="reload">${icon("refresh", { size: 15 })} Refresh</button>
            <a class="btn btn-secondary" href="/app/tracker">${icon("kanban", { size: 15 })} Tracker</a>
            <a class="btn btn-primary" href="/app/automation">${icon("cpu", { size: 15 })} Autopilot settings</a>
          `,
        })}

        <div class="queue-modes" aria-label="Apply modes explained">
          ${Object.entries(APPLY_MODES).map(([key, meta]) => html`<div class="${cx("queue-mode-card", key === activeMode && "active")}">
            <div class="queue-mode-head">
              ${icon(meta.icon, { size: 14 })}
              <span>${meta.label}</span>
              ${key === activeMode ? html`<span class="queue-mode-tag">Active</span>` : ""}
            </div>
            <p>${meta.help}</p>
          </div>`)}
        </div>

        ${s.automation ? callout(
          s.automation.paused ? "warning" : "info",
          s.automation.paused ? "pause" : "info",
          html`<strong>${s.automation.paused ? "Autopilot is paused." : `Daily cap: ${s.automation.applications_today ?? 0} / ${s.automation.daily_cap ?? "—"} submitted today.`}</strong> ${totalIssues ? `${totalIssues} queued ${totalIssues === 1 ? "item has" : "items have"} verification issues to clear.` : readyItems.length ? `${readyItems.length} zero-issue ${readyItems.length === 1 ? "application is" : "applications are"} ready to approve.` : "All clear."}`,
          "mb-4",
        ) : ""}

        ${s.loading ? loading("Loading queue") : s.error ? errorState(s.error) : html`
          ${tabs(tabItems, s.filter, "tab")}

          ${readyItems.length > 0 ? html`<div class="bulk-bar" role="region" aria-label="Bulk approval">
            <label class="check-row">
              <input type="checkbox" data-change="toggleSelectAll" ${attr("checked", selectedSet.size === readyItems.length && readyItems.length > 0)} />
              <span class="mono small">${selectedSet.size ? `${selectedSet.size} selected` : `${readyItems.length} zero-issue ready`}</span>
            </label>
            <span class="muted small grow">Bulk approve only includes pending items with zero verification issues.</span>
            ${selectedSet.size > 0 ? html`<button type="button" class="btn btn-ghost btn-sm" data-action="clearSelection">Clear</button>` : ""}
            <button type="button" class="${cx("btn btn-primary btn-sm", s.bulkBusy && "loading")}" data-action="bulkApprove" ${attr("disabled", s.bulkBusy)}>
              ${icon("checkCircle", { size: 14 })} ${selectedSet.size ? `Approve ${selectedSet.size} selected` : `Approve all ${readyItems.length} ready`}
            </button>
          </div>` : ""}

          ${!s.items.length ? emptyState({
            iconName: "queue",
            title: "Your queue is clear",
            message: "Shortlist strong matches in Job Discovery or enable automatic queueing in Automation to stage application packets here.",
            action: html`<a class="btn btn-primary" href="/app/discovery">${icon("radar", { size: 15 })} Browse discovery</a>
              <a class="btn btn-secondary" href="/app/recommended">${icon("target", { size: 15 })} Recommended</a>`,
          }) : visibleGroups.length === 0 ? emptyState({
            iconName: "checkCircle",
            title: `No items in ${GROUPS.find((g) => g.key === s.filter)?.title || s.filter}`,
            message: "Switch tabs to inspect other queue stages.",
            action: html`<button type="button" class="btn btn-secondary" data-action="tab" data-value="all">Show all</button>`,
          }) : visibleGroups.map((g) => {
            const list = grouped[g.key] || [];
            return html`<section class="queue-group" data-key="grp-${g.key}">
              <header class="queue-group-head">
                <div class="queue-group-title">
                  <h2>${g.title}</h2>
                  <span class="queue-group-count">${list.length}</span>
                  <span class="muted small">${g.desc}</span>
                </div>
              </header>
              <div class="stack-sm">${list.map((app) => renderCard(app, selectedSet))}</div>
            </section>`;
          })}
        `}
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.load(v),
      tab: (e, el, v) => v.set({ filter: el.dataset.value }),
      toggleSelect(e, el, v) {
        const id = el.dataset.id;
        const set = new Set(v.state.selected);
        if (el.checked) set.add(id); else set.delete(id);
        v.set({ selected: Array.from(set) });
      },
      toggleSelectAll(e, el, v) {
        const ids = el.checked ? v.state.items.filter(isReadyToApprove).map((a) => a.id) : [];
        v.set({ selected: ids });
      },
      clearSelection: (e, el, v) => v.set({ selected: [] }),

      async approve(e, el, v) {
        const id = el.dataset.id;
        await withBusy(el, async () => {
          try {
            await api.post(`/applications/${id}/approve`);
            toast("Application approved and queued", "success");
            await v.load(v);
            refreshCounts();
          } catch (err) {
            notifyError(err, "Could not approve application");
          }
        });
      },

      async bulkApprove(e, el, v) {
        const readyIds = v.state.items.filter(isReadyToApprove).map((a) => a.id);
        const targets = v.state.selected.length ? v.state.selected.filter((id) => readyIds.includes(id)) : readyIds;
        if (!targets.length) return toast("No zero-issue pending applications to approve.", "warning");
        const ok = await confirmDialog({
          title: `Approve ${targets.length} application${targets.length === 1 ? "" : "s"}?`,
          message: "Only pending items with zero verification issues are included. They will be queued according to their submission method.",
          confirmLabel: `Approve ${targets.length}`,
        });
        if (!ok) return;
        v.set({ bulkBusy: true });
        const results = await Promise.allSettled(targets.map((id) => api.post(`/applications/${id}/approve`)));
        const succeeded = results.filter((r) => r.status === "fulfilled").length;
        const failed = results.length - succeeded;
        v.set({ bulkBusy: false, selected: [] });
        toast(
          failed ? `Approved ${succeeded}, ${failed} failed` : `Approved ${succeeded} application${succeeded === 1 ? "" : "s"}`,
          failed ? "warning" : "success",
        );
        await v.load(v);
        refreshCounts();
      },

      async reject(e, el, v) {
        const id = el.dataset.id;
        const app = v.state.items.find((a) => a.id === id);
        const ok = await confirmDialog({
          title: "Reject this application?",
          message: `${appTitle(app)} at ${appCompany(app)} will be moved to Withdrawn and removed from the queue.`,
          confirmLabel: "Reject & withdraw",
          danger: true,
        });
        if (!ok) return;
        await withBusy(el, async () => {
          try {
            await api.post(`/applications/${id}/reject`);
            toast("Application withdrawn", "info");
            await v.load(v);
            refreshCounts();
          } catch (err) {
            notifyError(err, "Could not reject application");
          }
        });
      },

      async recheck(e, el, v) {
        const id = el.dataset.id;
        await withBusy(el, async () => {
          try {
            const updated = await api.post(`/applications/${id}/recheck`);
            const issues = updated?.verification_issues?.length || 0;
            toast(issues ? `Recheck complete: ${issues} issue${issues === 1 ? "" : "s"} remaining` : "All verification checks passed", issues ? "warning" : "success");
            await v.load(v);
            refreshCounts();
          } catch (err) {
            notifyError(err, "Recheck failed");
          }
        });
      },

      async markSubmitted(e, el, v) {
        const app = v.state.items.find((a) => a.id === el.dataset.id);
        if (!app) return;
        const saved = await openMarkSubmittedModal(app);
        if (saved) {
          toast("Marked as submitted", "success");
          await v.load(v);
          refreshCounts();
        }
      },
    },
  };
}
