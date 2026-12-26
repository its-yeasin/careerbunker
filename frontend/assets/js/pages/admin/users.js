// Admin Users — search, filter, inspect drawer, edit role/plan/flags, revoke sessions & delete.
import { api } from "../../lib/api.js";
import { attr, cx, html } from "../../lib/dom.js";
import { fmtDateTime, timeAgo, titleCase } from "../../lib/format.js";
import { store } from "../../lib/store.js";
import { confirmDialog, notifyError, openDrawer, toast } from "../../lib/ui.js";
import { icon } from "../../components/icons.js";
import { avatar, badge, emptyState, errorState, loading, pageHeader, pagination, toggle } from "../../components/widgets.js";
import { levelBadge, options, timeCell, validationText } from "../_ops.js";

function openUserDrawer(userId, currentUserId) {
  return openDrawer({
    title: "User account",
    subtitle: userId,
    size: "md",
    view: {
      state: { loading: true, error: null, data: null, saving: false, changed: false },
      async init(v) {
        try {
          const data = await api.get(`/admin/users/${userId}`);
          v.set({ loading: false, data });
        } catch (err) {
          v.set({ loading: false, error: err });
        }
      },
      render(s) {
        if (s.loading) return loading("Loading user details");
        if (s.error) return errorState(s.error);
        const u = s.data?.user || {};
        const stats = s.data?.stats || {};
        const activity = s.data?.recent_activity || [];
        const isSelf = u.id === currentUserId;
        const statEntries = Object.entries(stats).filter(([, val]) => typeof val === "number" || typeof val === "string");

        return html`<div class="stack">
          <div class="admin-user-head">
            ${avatar(u.full_name || u.email, { size: 42 })}
            <div class="grow">
              <h3>${u.full_name || "Unnamed user"} ${isSelf ? badge("You", "accent") : ""}</h3>
              <div class="small muted">${u.email}</div>
              <div class="tiny mono muted">Joined ${fmtDateTime(u.created_at)} · Last login ${u.last_login_at ? timeAgo(u.last_login_at) : "Never"}</div>
            </div>
          </div>

          ${statEntries.length ? html`<div class="admin-drawer-stats">
            ${statEntries.map(([k, val]) => html`<div class="admin-drawer-stat">
              <span>${titleCase(k)}</span>
              <b>${val}</b>
            </div>`)}
          </div>` : ""}

          <form data-submit="save" class="stack" novalidate>
            <div class="form-grid">
              <label class="field">
                <span class="field-label">Role</span>
                <select name="role" ${attr("disabled", isSelf)}>
                  ${options(["user", "admin"], u.role || "user", titleCase)}
                </select>
                ${isSelf ? html`<span class="field-help">Cannot demote your own admin role.</span>` : ""}
              </label>
              <label class="field">
                <span class="field-label">Plan</span>
                <select name="plan">
                  ${options([
                    { value: "free", label: "Recruit (free)" },
                    { value: "pro", label: "Operator (pro)" },
                    { value: "team", label: "Command (team)" },
                  ], u.plan || "free")}
                </select>
              </label>
            </div>
            <div>
              ${toggle({ label: "Account active", name: "is_active", checked: u.is_active !== false, disabled: isSelf, help: "Inactive accounts cannot sign in or run automation." })}
              ${toggle({ label: "Email verified", name: "email_verified", checked: !!u.email_verified, help: "Manually mark or clear email verification status." })}
            </div>

            <div class="row-end">
              <button type="submit" class="${cx("btn btn-primary btn-sm", s.saving && "loading")}">${icon("check", { size: 14 })} Save changes</button>
            </div>
          </form>

          <hr class="mt-0 mb-2" />

          <div class="row-between row-wrap">
            <button type="button" class="btn btn-secondary btn-sm" data-action="revokeSessions">${icon("logout", { size: 14 })} Revoke all sessions</button>
            <button type="button" class="btn btn-danger btn-sm" data-action="deleteUser" ${attr("disabled", isSelf)} title="${isSelf ? "You cannot delete your own account from admin" : "Delete user"}">
              ${icon("trash", { size: 14 })} Delete user
            </button>
          </div>

          <section class="stack-sm">
            <span class="designation">Recent activity (${activity.length})</span>
            ${activity.length === 0
              ? html`<p class="muted small">No activity recorded for this user.</p>`
              : html`<div class="subpanel-list">
                ${activity.map((a) => html`<div class="subpanel-item" data-key="ua-${a.id}">
                  <div class="row-between">
                    <span class="row">${levelBadge(a.level)} <b class="mono tiny">${a.action}</b></span>
                    ${timeCell(a.created_at)}
                  </div>
                  ${a.message ? html`<div class="tiny text-2">${a.message}</div>` : ""}
                </div>`)}
              </div>`}
          </section>
        </div>`;
      },
      actions: {
        async save(e, form, data, v) {
          const isSelf = v.state.data?.user?.id === currentUserId;
          const body = { plan: data.plan, email_verified: !!data.email_verified };
          if (!isSelf) {
            body.role = data.role;
            body.is_active = !!data.is_active;
          }
          v.set({ saving: true });
          try {
            const updated = await api.patch(`/admin/users/${userId}`, body);
            toast("User updated", "success");
            v.set({ saving: false, changed: true, data: { ...v.state.data, user: updated } });
          } catch (err) {
            v.set({ saving: false });
            notifyError(err, validationText(err));
          }
        },
        async revokeSessions() {
          const ok = await confirmDialog({
            title: "Revoke all sessions?",
            message: "This user will be logged out on every device.",
            confirmLabel: "Revoke sessions",
            danger: true,
          });
          if (!ok) return;
          try {
            await api.post(`/admin/users/${userId}/revoke-sessions`);
            toast("All sessions revoked", "success");
          } catch (err) {
            notifyError(err, "Could not revoke sessions");
          }
        },
        async deleteUser(e, el, v) {
          const ok = await confirmDialog({
            title: "Delete this user permanently?",
            message: "All profile data, resumes, jobs, applications, and logs belonging to this user will be removed.",
            confirmLabel: "Delete user",
            danger: true,
          });
          if (!ok) return;
          try {
            await api.del(`/admin/users/${userId}`);
            toast("User deleted", "info");
            v.close(true);
          } catch (err) {
            notifyError(err, "Could not delete user");
          }
        },
      },
    },
  });
}

export default function adminUsersPage() {
  return {
    state: {
      loading: true,
      error: null,
      data: { items: [], total: 0, page: 1, pages: 1 },
      filters: { q: "", role: "", plan: "", page: 1 },
    },

    init(view) {
      return this.load(view);
    },

    async load(view) {
      view.set({ loading: !view.state.data.items.length, error: null });
      const f = view.state.filters;
      try {
        const data = await api.get("/admin/users", {
          q: f.q || undefined,
          role: f.role || undefined,
          plan: f.plan || undefined,
          page: f.page || 1,
          page_size: 25,
        });
        view.set({ loading: false, data });
      } catch (err) {
        view.set({ loading: false, error: err });
      }
    },

    render(s) {
      const f = s.filters;
      const items = s.data.items || [];
      return html`<div>
        ${pageHeader({
          code: "ADM-02 · DIRECTORY",
          title: "Users",
          description: "Search accounts, inspect tenant activity, adjust plans or roles, revoke sessions, and manage account status.",
          actions: html`<button type="button" class="btn btn-secondary" data-action="reload">${icon("refresh", { size: 15 })} Refresh</button>`,
        })}

        <div class="filters">
          <div class="search-input">
            ${icon("search", { size: 15 })}
            <input name="q" value="${f.q}" placeholder="Search by name or email…" aria-label="Search users" data-input="search" />
          </div>
          <select name="role" aria-label="Filter by role" data-change="filterChange">
            <option value="">All roles</option>
            ${options(["user", "admin"], f.role, titleCase)}
          </select>
          <select name="plan" aria-label="Filter by plan" data-change="filterChange">
            <option value="">All plans</option>
            ${options(["free", "pro", "team"], f.plan, titleCase)}
          </select>
          ${f.q || f.role || f.plan ? html`<button type="button" class="btn btn-ghost btn-sm" data-action="clearFilters">Clear</button>` : ""}
        </div>

        ${s.loading ? loading("Loading users") : s.error ? errorState(s.error) : items.length === 0 ? emptyState({
          iconName: "users",
          title: "No users match your filters",
        }) : html`<div class="panel panel-flush">
          <div class="table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th>User</th>
                  <th>Role</th>
                  <th>Plan</th>
                  <th>Status</th>
                  <th class="num">Jobs</th>
                  <th class="num">Apps</th>
                  <th>Joined</th>
                  <th>Last login</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                ${items.map((u) => html`<tr data-key="usr-${u.id}">
                  <td>
                    <div class="row">
                      ${avatar(u.full_name || u.email, { size: 30 })}
                      <div class="grow">
                        <div class="list-item-title">${u.full_name || "Unnamed"}</div>
                        <div class="list-item-sub">${u.email}</div>
                      </div>
                    </div>
                  </td>
                  <td>${badge(titleCase(u.role || "user"), u.role === "admin" ? "accent" : "neutral")}</td>
                  <td>${badge(titleCase(u.plan || "free"), u.plan === "team" ? "accent" : u.plan === "pro" ? "success" : "outline")}</td>
                  <td>
                    <div class="row">
                      ${badge(u.is_active !== false ? "Active" : "Disabled", u.is_active !== false ? "success" : "danger", { dot: true })}
                      ${u.email_verified ? badge("Verified", "info") : badge("Unverified", "warning")}
                    </div>
                  </td>
                  <td class="num">${u.jobs_count ?? u.job_count ?? u.jobs ?? "—"}</td>
                  <td class="num">${u.applications_count ?? u.application_count ?? u.applications ?? "—"}</td>
                  <td>${timeCell(u.created_at)}</td>
                  <td>${timeCell(u.last_login_at)}</td>
                  <td>
                    <button type="button" class="btn btn-secondary btn-xs" data-action="inspect" data-id="${u.id}">Inspect</button>
                  </td>
                </tr>`)}
              </tbody>
            </table>
          </div>
          <div class="panel-body">${pagination(s.data, "page")}</div>
        </div>`}
      </div>`;
    },

    actions: {
      reload: (e, el, v) => v.load(v),
      search(e, el, v) {
        v.set({ filters: { ...v.state.filters, q: el.value.trim(), page: 1 } });
        v.load(v);
      },
      filterChange(e, el, v) {
        v.set({ filters: { ...v.state.filters, [el.name]: el.value, page: 1 } });
        v.load(v);
      },
      clearFilters(e, el, v) {
        v.set({ filters: { q: "", role: "", plan: "", page: 1 } });
        v.load(v);
      },
      page(e, el, v) {
        v.set({ filters: { ...v.state.filters, page: Number(el.dataset.value) || 1 } });
        v.load(v);
      },
      async inspect(e, el, v) {
        const changed = await openUserDrawer(el.dataset.id, store.get().user?.id);
        if (changed) await v.load(v);
      },
    },
  };
}
