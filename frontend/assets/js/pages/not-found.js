// 404 fallback page.
import { html } from "../lib/dom.js";
import { icon, logoMark } from "../components/icons.js";
import { hazard } from "../components/widgets.js";

export default function notFound({ user }) {
  return {
    render() {
      return html`<div class="not-found">
        <div class="not-found-card">
          ${hazard()}
          ${logoMark(32)}
          <div class="not-found-code">404</div>
          <div class="designation">SECTOR UNREACHABLE</div>
          <h1>Route not found</h1>
          <p class="muted">The path <code>${location.pathname}</code> does not exist in CareerBunker. Check the URL or return to your command center.</p>
          <div class="row" style="flex-wrap:wrap;justify-content:center;margin-top:8px">
            <a class="btn btn-primary" href="${user ? "/app" : "/"}">${icon("arrowRight", { size: 15 })} ${user ? "Open dashboard" : "Back to home"}</a>
            <button type="button" class="btn btn-secondary" data-action="back">${icon("chevronLeft", { size: 15 })} Go back</button>
          </div>
        </div>
      </div>`;
    },
    actions: {
      back() {
        history.back();
      },
    },
  };
}
