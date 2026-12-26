// Notifications — inbox with unread/kind filters, mark read/all, delete & test delivery.
import { api } from "../../lib/api.js";
import { cx, html } from "../../lib/dom.js";
import { timeAgo, titleCase } from "../../lib/format.js";
import { notifyError, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import { badge, emptyState, errorState, loading, pageHeader, pagination, segmented } from "../../components/widgets.js";
import { refreshCounts } from "../../main.js";
import { options, withBusy } from "../_ops.js";

const KINDS = ["job_match", "application_update", "interview", "offer", "automation", "system", "digest"];
const KIND_ICON = {
  job_match: "target",
  application_update: "kanban",
  interview: "calendar",
  offer: "award",
  automation: "cpu",
  system: "info",
  digest: "mail",
};

export default function notificationsPage({ navigate }) {
  return {
    state: {
      loading: true,
      error: null,
      data: { items: [], total: 0, page: 1, pages: 1 },
      unreadOnly: false,
      kind: "",
      page: 1,
    },

    init(view) {
      return this.load(view);
    },

    async load(view) {
      view.set({ loading: !view.state.data.items.length, error: null });
      try {
        const res = await api.get("/notifications", {
          unread: view.state.unreadOnly ? "true" : undefined,
          kind: view.state.kind || undefined,
          page: view.state.page || 1,
          page_size: 25,
        });
        view.set({ loading: false, data: res });
      } catch (err) {
        view.set({ loading: false, error: err });
      }
    },

    render(s) {
      const items = s.data.items || [];
      const hasUnreadOnPage = items.some((n) => !n.read_at);

      return html`<div>
        ${pageHeader({
          code: "SYS-03 · ALERTS",
          title: "Notifications",
          description: "High-score job matches, application updates, upcoming interviews, offers, and autopilot alerts.",
          actions: html`
            <button type="button" class="btn btn-secondary" data-action="sendTest">${icon("send", { size: 15 })} Send test</button>
            <button type="button" class="btn btn-primary" data-action="markAllRead">${icon("checkCircle", { size: 15 })} Mark all read</button>
          `,
        })}

        <div class="filters">
          ${segmented([
            { key: "all", label: "All" },
            { key: "unread", label: "Unread only" },
          ], s.unreadOnly ? "unread" : "all", "toggleUnread")}
          <select name="kind" aria-label="Filter by notification kind" data-change="filterKind">
            <option value="">All categories</option>
            ${options(KINDS, s.kind, titleCase)}
          </select>
          <button type="button" class="btn btn-ghost btn-sm" data-action="reload">${icon("refresh", { size: 14 })} Refresh</button>
        </div>

        ${s.loading ? loading("Loading notifications") : s.error ? errorState(s.error) : items.length === 0 ? emptyState({
          iconName: "bell",
          title: s.unreadOnly ? "All caught up" : "No notifications yet",
          message: s.unreadOnly ? "You have no unread alerts." : "Use Send test to verify your in-app, email, and webhook channels.",
          action: s.unreadOnly
            ? html`<button type="button" class="btn btn-secondary" data-action="toggleUnread" data-value="all">Show all notifications</button>`
            : html`<button type="button" class="btn btn-primary" data-action="sendTest">${icon("send", { size: 14 })} Send test notification</button>`,
        }) : html`<div class="panel panel-flush">
          <div class="notif-list">
            ${items.map((n) => {
              const unread = !n.read_at;
              return html`<article class="${cx("notif-item", unread && "unread", `sev-${n.severity || "info"}`)}" data-key="ntf-${n.id}">
                <div class="notif-icon">${icon(KIND_ICON[n.kind] || "bell", { size: 17 })}</div>
                <div class="grow">
                  <div class="notif-title">
                    ${unread ? html`<i class="notif-unread-dot" aria-label="Unread"></i>` : ""}
                    <span>${n.title}</span>
                    ${badge(titleCase(n.kind || "system"), n.severity === "critical" ? "danger" : n.severity === "warning" ? "warning" : n.severity === "success" ? "success" : "neutral")}
                  </div>
                  ${n.body ? html`<div class="notif-body">${n.body}</div>` : ""}
                  <div class="notif-meta">
                    <span class="mono">${timeAgo(n.created_at)}</span>
                    ${Array.isArray(n.channels) && n.channels.length ? html`<span>via ${n.channels.join(", ")}</span>` : ""}
                  </div>
                </div>
                <div class="notif-actions">
                  ${n.link ? html`<button type="button" class="btn btn-secondary btn-xs" data-action="openLink" data-id="${n.id}" data-link="${n.link}">Open ${icon("arrowRight", { size: 12 })}</button>` : ""}
                  ${unread ? html`<button type="button" class="btn btn-ghost btn-xs" data-action="markRead" data-id="${n.id}" title="Mark as read">${icon("check", { size: 13 })} Read</button>` : ""}
                  <button type="button" class="icon-btn sm danger" data-action="remove" data-id="${n.id}" title="Delete notification" aria-label="Delete notification">${icon("trash", { size: 13 })}</button>
                </div>
              </article>`;
            })}
          </div>
          <div class="panel-body">${pagination(s.data, "page")}</div>
        </div>`}
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.load(v),
      toggleUnread(e, el, v) {
        const unreadOnly = el.dataset.value === "unread";
        v.set({ unreadOnly, page: 1 });
        v.load(v);
      },
      filterKind(e, el, v) {
        v.set({ kind: el.value, page: 1 });
        v.load(v);
      },
      page(e, el, v) {
        v.set({ page: Number(el.dataset.value) || 1 });
        v.load(v);
      },
      async markRead(e, el, v) {
        const id = el.dataset.id;
        await withBusy(el, async () => {
          try {
            await api.post(`/notifications/${id}/read`);
            await v.load(v);
            refreshCounts();
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async openLink(e, el) {
        const id = el.dataset.id;
        const link = el.dataset.link;
        try {
          await api.post(`/notifications/${id}/read`);
          refreshCounts();
        } catch { /* navigate anyway */ }
        if (link.startsWith("http")) window.open(link, "_blank", "noopener,noreferrer");
        else navigate(link);
      },
      async markAllRead(e, el, v) {
        await withBusy(el, async () => {
          try {
            const res = await api.post("/notifications/read-all");
            toast(res?.count ? `Marked ${res.count} read` : "All notifications marked read", "success");
            await v.load(v);
            refreshCounts();
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async remove(e, el, v) {
        await withBusy(el, async () => {
          try {
            await api.del(`/notifications/${el.dataset.id}`);
            await v.load(v);
            refreshCounts();
          } catch (err) {
            notifyError(err);
          }
        });
      },
      async sendTest(e, el, v) {
        await withBusy(el, async () => {
          try {
            const res = await api.post("/notifications/test");
            const ch = Array.isArray(res?.channels) && res.channels.length ? res.channels.join(", ") : "enabled channels";
            toast(`Test notification sent (${ch})`, "success");
            await v.load(v);
            refreshCounts();
          } catch (err) {
            notifyError(err, "Could not send test notification");
          }
        });
      },
    },
  };
}
