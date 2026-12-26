// Interviews & Offers — schedule rounds, week strip, ICS downloads, offer comparison.
import { api } from "../../lib/api.js";
import { cx, html } from "../../lib/dom.js";
import { fmtDate, fmtDateTime, money, parseDate, titleCase } from "../../lib/format.js";
import { confirmDialog, notifyError, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import { badge, emptyState, errorState, loading, pageHeader, statCard, statusBadge, tabs } from "../../components/widgets.js";
import {
  INTERVIEW_OUTCOMES,
  OFFER_STATUSES,
  deadlineLabel,
  downloadIcs,
  isUrl,
  offerComp,
  openInterviewModal,
  openOfferModal,
  options,
  withBusy,
} from "../_ops.js";

function dayKey(d) {
  const dt = parseDate(d);
  if (!dt) return "";
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
}

function buildWeekDays(interviews) {
  const counts = {};
  for (const iv of interviews) {
    const k = dayKey(iv.scheduled_at);
    if (k) counts[k] = (counts[k] || 0) + 1;
  }
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(today.getTime() + i * 86400000);
    const key = dayKey(d);
    return {
      key,
      name: d.toLocaleDateString(undefined, { weekday: "short" }),
      num: d.getDate(),
      today: i === 0,
      count: counts[key] || 0,
    };
  });
}

function renderInterviewCard(iv) {
  const d = parseDate(iv.scheduled_at);
  const app = iv.application || {};
  return html`<article class="interview-card" data-key="iv-${iv.id}">
    <div class="interview-date-box">
      <span class="m">${d ? d.toLocaleDateString(undefined, { month: "short" }) : "TBD"}</span>
      <span class="d">${d ? d.getDate() : "—"}</span>
      <span class="t">${d ? d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }) : ""}</span>
    </div>

    <div class="stack-sm grow">
      <div class="row row-wrap">
        <strong style="font-size:15px">${iv.round_name || "Interview"}</strong>
        ${badge(titleCase(iv.interview_type || "video"), "outline")}
        ${statusBadge(iv.outcome || "pending")}
      </div>
      <div class="muted small">
        <a class="link" href="/app/applications/${iv.application_id}">${app.company || "Application"}${app.role_title ? ` — ${app.role_title}` : ""}</a>
        · ${iv.duration_minutes || 60} min
        ${d ? ` · ${fmtDateTime(d)}` : ""}
      </div>
      ${iv.location ? html`<div class="small">${icon(isUrl(iv.location) ? "video" : "map", { size: 13 })} ${isUrl(iv.location) ? html`<a class="link" href="${iv.location}" target="_blank" rel="noopener noreferrer">${iv.location}</a>` : iv.location}</div>` : ""}
      ${iv.interviewers ? html`<div class="small muted">${icon("users", { size: 13 })} ${iv.interviewers}</div>` : ""}
      ${iv.preparation_notes ? html`<p class="small text-2 mt-0">${iv.preparation_notes}</p>` : ""}
      ${iv.feedback ? html`<p class="small muted mt-0"><b>Debrief:</b> ${iv.feedback}</p>` : ""}
    </div>

    <div class="interview-side">
      <select aria-label="Update outcome for ${iv.round_name}" data-change="updateOutcome" data-id="${iv.id}" style="width:auto;min-width:130px">
        ${options(INTERVIEW_OUTCOMES, iv.outcome || "pending", titleCase)}
      </select>
      <div class="row">
        <button type="button" class="btn btn-secondary btn-xs" data-action="ics" data-id="${iv.id}" title="Download calendar invite">${icon("calendar", { size: 13 })} .ics</button>
        <button type="button" class="icon-btn sm" data-action="editInterview" data-id="${iv.id}" title="Edit interview" aria-label="Edit interview">${icon("edit", { size: 14 })}</button>
        <button type="button" class="icon-btn sm danger" data-action="deleteInterview" data-id="${iv.id}" title="Delete interview" aria-label="Delete interview">${icon("trash", { size: 14 })}</button>
      </div>
    </div>
  </article>`;
}

export default function interviewsPage({ query }) {
  return {
    state: {
      tab: query.tab === "offers" ? "offers" : "interviews",
      loading: true,
      error: null,
      upcoming: [],
      past: [],
      offers: [],
      selectedDay: "",
    },

    init(view) {
      return this.load(view);
    },

    async load(view) {
      view.set({ loading: !view.state.upcoming.length && !view.state.past.length && !view.state.offers.length, error: null });
      try {
        const [up, pa, of] = await Promise.all([
          api.get("/interviews", { upcoming: "true" }),
          api.get("/interviews", { upcoming: "false" }),
          api.get("/offers"),
        ]);
        view.set({ loading: false, upcoming: up.items || [], past: pa.items || [], offers: of.items || [] });
      } catch (err) {
        view.set({ loading: false, error: err });
      }
    },

    renderInterviews(s) {
      const week = buildWeekDays(s.upcoming);
      const filteredUpcoming = s.selectedDay ? s.upcoming.filter((iv) => dayKey(iv.scheduled_at) === s.selectedDay) : s.upcoming;

      return html`<div class="stack-lg">
        <section aria-label="Next 7 days">
          <div class="row-between mb-2">
            <span class="designation">Next 7 days</span>
            ${s.selectedDay ? html`<button type="button" class="btn btn-ghost btn-xs" data-action="clearDay">Clear day filter</button>` : ""}
          </div>
          <div class="week-strip">
            ${week.map((day) => html`<button type="button" class="${cx("week-day", day.today && "today", s.selectedDay === day.key && "active")}" data-action="pickDay" data-value="${day.key}" aria-pressed="${s.selectedDay === day.key}">
              <span class="week-day-name">${day.name}</span>
              <span class="week-day-num">${day.num}</span>
              <span class="week-day-dots">${Array.from({ length: Math.min(3, day.count) }, () => html`<i></i>`)}</span>
              <span class="week-day-count">${day.count ? `${day.count} round${day.count === 1 ? "" : "s"}` : "—"}</span>
            </button>`)}
          </div>
        </section>

        <section class="stack-sm">
          <div class="row-between">
            <h2>Upcoming ${s.selectedDay ? `(${filteredUpcoming.length} on ${fmtDate(s.selectedDay)})` : `(${s.upcoming.length})`}</h2>
          </div>
          ${filteredUpcoming.length === 0
            ? emptyState({
                iconName: "calendar",
                title: s.selectedDay ? "No interviews on this day" : "No upcoming interviews",
                message: s.selectedDay ? "Select another day or clear the filter." : "Schedule a round as soon as a recruiter reaches out to keep prep notes and calendar invites together.",
                action: s.selectedDay
                  ? html`<button type="button" class="btn btn-secondary" data-action="clearDay">Show all upcoming</button>`
                  : html`<button type="button" class="btn btn-primary" data-action="newInterview">${icon("plus", { size: 15 })} Schedule interview</button>`,
              })
            : html`<div class="stack-sm">${filteredUpcoming.map(renderInterviewCard)}</div>`}
        </section>

        ${s.past.length > 0 ? html`<section class="stack-sm">
          <h2>Past rounds (${s.past.length})</h2>
          <div class="stack-sm">${s.past.map(renderInterviewCard)}</div>
        </section>` : ""}
      </div>`;
    },

    renderOffers(s) {
      if (!s.offers.length) {
        return emptyState({
          iconName: "award",
          title: "No offers recorded yet",
          message: "When offers arrive, log compensation, equity, benefits, and deadlines here to compare side by side.",
          action: html`<button type="button" class="btn btn-primary" data-action="newOffer">${icon("plus", { size: 15 })} Record offer</button>`,
        });
      }
      const activeOffers = s.offers.filter((o) => !["declined", "expired"].includes(o.status));
      const bestAnnual = Math.max(0, ...activeOffers.map(offerComp));

      return html`<div class="panel panel-flush">
        <div class="table-wrap">
          <table class="table">
            <thead>
              <tr>
                <th>Company &amp; Role</th>
                <th>Base (annualized)</th>
                <th>Bonus</th>
                <th>Equity</th>
                <th>Start date</th>
                <th>Decision deadline</th>
                <th>Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              ${s.offers.map((of) => {
                const annual = offerComp(of);
                const isBest = bestAnnual > 0 && annual === bestAnnual && !["declined", "expired"].includes(of.status);
                const app = of.application || {};
                return html`<tr data-key="of-${of.id}">
                  <td>
                    <div class="list-item-title"><a class="link" href="/app/applications/${of.application_id}">${app.company || "Company"}</a></div>
                    <div class="list-item-sub">${app.role_title || "Role"}</div>
                    ${of.benefits ? html`<div class="tiny muted mt-2">Benefits: ${of.benefits}</div>` : ""}
                    ${of.notes ? html`<div class="tiny faint">${of.notes}</div>` : ""}
                  </td>
                  <td>
                    <div class="offer-comp">
                      ${of.base_salary ? money(of.base_salary, of.currency || "USD", false) : "—"}
                      ${isBest ? html`<span class="offer-best">Top</span>` : ""}
                    </div>
                    <div class="tiny mono muted">${of.salary_period ? `per ${of.salary_period}` : ""}${of.salary_period && of.salary_period !== "year" && annual ? ` · ~${money(annual, of.currency || "USD", true)}/yr` : ""}</div>
                  </td>
                  <td class="small">${of.bonus || html`<span class="faint">—</span>`}</td>
                  <td class="small">${of.equity || html`<span class="faint">—</span>`}</td>
                  <td class="small mono">${of.start_date ? fmtDate(of.start_date) : html`<span class="faint">—</span>`}</td>
                  <td>${deadlineLabel(of.decision_deadline)}</td>
                  <td>
                    <select aria-label="Offer status for ${app.company || "offer"}" data-change="updateOfferStatus" data-id="${of.id}" style="width:auto;min-width:128px">
                      ${options(OFFER_STATUSES, of.status || "received", titleCase)}
                    </select>
                  </td>
                  <td>
                    <div class="row-end">
                      <button type="button" class="icon-btn sm" data-action="editOffer" data-id="${of.id}" title="Edit offer" aria-label="Edit offer">${icon("edit", { size: 14 })}</button>
                      <button type="button" class="icon-btn sm danger" data-action="deleteOffer" data-id="${of.id}" title="Delete offer" aria-label="Delete offer">${icon("trash", { size: 14 })}</button>
                    </div>
                  </td>
                </tr>`;
              })}
            </tbody>
          </table>
        </div>
      </div>`;
    },

    render(s) {
      const activeOffers = s.offers.filter((o) => !["declined", "expired"].includes(o.status));
      const bestOffer = activeOffers.reduce((best, o) => (offerComp(o) > offerComp(best) ? o : best), null);
      const passedCount = [...s.upcoming, ...s.past].filter((iv) => iv.outcome === "passed").length;

      return html`<div>
        ${pageHeader({
          code: "OPS-03 · CLOSING",
          title: "Interviews & Offers",
          description: "Coordinate upcoming rounds, export calendar invites, record debrief notes, and compare compensation offers side by side.",
          actions: html`
            <button type="button" class="btn btn-secondary" data-action="newOffer">${icon("award", { size: 15 })} Record offer</button>
            <button type="button" class="btn btn-primary" data-action="newInterview">${icon("plus", { size: 15 })} Schedule interview</button>
          `,
        })}

        <div class="stats">
          ${statCard({ label: "Upcoming rounds", value: s.upcoming.length, iconName: "calendar", tone: s.upcoming.length ? "accent" : "" })}
          ${statCard({ label: "Passed rounds", value: passedCount, iconName: "checkCircle", tone: passedCount ? "success" : "" })}
          ${statCard({ label: "Active offers", value: activeOffers.length, iconName: "award", tone: activeOffers.length ? "success" : "" })}
          ${statCard({ label: "Highest base", value: bestOffer?.base_salary ? money(offerComp(bestOffer), bestOffer.currency || "USD", true) : "—", hint: bestOffer?.application?.company || "annualized", iconName: "dollar" })}
        </div>

        ${tabs([
          { key: "interviews", label: "Interviews", count: s.upcoming.length + s.past.length },
          { key: "offers", label: "Offers", count: s.offers.length },
        ], s.tab, "tab")}

        ${s.loading ? loading("Loading schedule") : s.error ? errorState(s.error) : s.tab === "offers" ? this.renderOffers(s) : this.renderInterviews(s)}
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.load(v),
      tab: (e, el, v) => v.set({ tab: el.dataset.value }),
      pickDay(e, el, v) {
        const key = el.dataset.value;
        v.set({ selectedDay: v.state.selectedDay === key ? "" : key });
      },
      clearDay: (e, el, v) => v.set({ selectedDay: "" }),
      ics: (e, el) => downloadIcs(el.dataset.id),
      async newInterview(e, el, v) {
        const saved = await openInterviewModal();
        if (saved) await v.load(v);
      },
      async editInterview(e, el, v) {
        const iv = [...v.state.upcoming, ...v.state.past].find((x) => x.id === el.dataset.id);
        if (!iv) return;
        const saved = await openInterviewModal({ interview: iv });
        if (saved) await v.load(v);
      },
      async updateOutcome(e, el, v) {
        try {
          await api.put(`/interviews/${el.dataset.id}`, { outcome: el.value });
          toast(`Outcome set to ${titleCase(el.value)}`, "success");
          await v.load(v);
        } catch (err) {
          notifyError(err, "Could not update outcome");
        }
      },
      async deleteInterview(e, el, v) {
        const ok = await confirmDialog({ title: "Delete interview?", message: "This round will be permanently removed.", confirmLabel: "Delete", danger: true });
        if (!ok) return;
        await withBusy(el, async () => {
          try { await api.del(`/interviews/${el.dataset.id}`); toast("Interview deleted", "success"); await v.load(v); } catch (err) { notifyError(err); }
        });
      },
      async newOffer(e, el, v) {
        const saved = await openOfferModal();
        if (saved) { v.set({ tab: "offers" }); await v.load(v); }
      },
      async editOffer(e, el, v) {
        const of = v.state.offers.find((x) => x.id === el.dataset.id);
        if (!of) return;
        const saved = await openOfferModal({ offer: of });
        if (saved) await v.load(v);
      },
      async updateOfferStatus(e, el, v) {
        try {
          await api.put(`/offers/${el.dataset.id}`, { status: el.value });
          toast(`Offer marked ${titleCase(el.value)}`, "success");
          await v.load(v);
        } catch (err) {
          notifyError(err, "Could not update offer");
        }
      },
      async deleteOffer(e, el, v) {
        const ok = await confirmDialog({ title: "Delete offer?", message: "This offer record will be permanently removed.", confirmLabel: "Delete", danger: true });
        if (!ok) return;
        await withBusy(el, async () => {
          try { await api.del(`/offers/${el.dataset.id}`); toast("Offer deleted", "success"); await v.load(v); } catch (err) { notifyError(err); }
        });
      },
    },
  };
}
