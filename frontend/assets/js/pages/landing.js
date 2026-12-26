// Public marketing landing page (/ and /pricing).
import { api } from "../lib/api.js";
import { cx, html } from "../lib/dom.js";
import { applyTheme, store } from "../lib/store.js";
import { icon, logoMark } from "../components/icons.js";
import { hazard } from "../components/widgets.js";

const PIPELINE = [
  { num: "01", icon: "radar", title: "Discover", desc: "Polls public APIs, RSS feeds, ATS boards, and your own job-alert emails on a configurable schedule." },
  { num: "02", icon: "target", title: "Match", desc: "Scores every posting against skills, title, seniority, location, salary, and recency with clear reasons and gaps." },
  { num: "03", icon: "file", title: "Prepare", desc: "Selects or tailors your resume from existing verified facts, drafts cover letters, and maps library answers." },
  { num: "04", icon: "shield", title: "Approve", desc: "Every imported or AI-drafted item stays flagged UNVERIFIED until you confirm it. Nothing ships unreviewed." },
  { num: "05", icon: "kanban", title: "Track", desc: "Move applications from handoff or SMTP/webhook delivery through interviews, offers, and full audit history." },
];

const FEATURES = [
  { code: "SYS-01", icon: "radar", title: "Scheduled 24/7 Discovery", desc: "Background worker scans connected sources continuously with deduplication fingerprints and per-source sync logs." },
  { code: "SYS-02", icon: "target", title: "Explainable Match Scoring", desc: "Six-axis breakdown (skills, title, seniority, location, salary, recency) showing why a role fits and what is missing." },
  { code: "SYS-03", icon: "checkCircle", title: "Strict Verification Gate", desc: "Resume imports and AI drafts enter as unverified. Automated submission blocks until you explicitly verify key facts." },
  { code: "SYS-04", icon: "file", title: "ATS Resume Builder", desc: "Structured editor with bunker, classic, and compact templates, section reordering, live preview, and ATS checks." },
  { code: "SYS-05", icon: "wand", title: "Fact-Grounded Tailoring", desc: "Reorders and filters existing bullets and skills to match a target role—never inventing employers, titles, or dates." },
  { code: "SYS-06", icon: "mail", title: "Cover Letter Studio", desc: "Reusable templates with placeholders plus optional AI generation across tone and length, with PDF/DOCX/TXT export." },
  { code: "SYS-07", icon: "library", title: "Answer Library", desc: "Store verified answers to recurring screening questions, fuzzy-match new forms, and draft responses from verified facts." },
  { code: "SYS-08", icon: "queue", title: "Approval Queue & Packets", desc: "One-click handoff packets with copy-ready profile fields, answers, resume download, and verification issue checks." },
  { code: "SYS-09", icon: "kanban", title: "Pipeline & Offer Tracker", desc: "Track submitted, interviewing, offer, accepted, rejected, and withdrawn states with events, reminders, and notes." },
  { code: "SYS-10", icon: "calendar", title: "Interview Scheduling", desc: "Log interview rounds, prep notes, interviewers, outcomes, and export .ics calendar invites straight to your calendar." },
  { code: "SYS-11", icon: "plug", title: "Encrypted Connections", desc: "IMAP alert ingestion, SMTP self-send, and webhooks encrypted at rest with Fernet—secrets are never returned by the API." },
  { code: "SYS-12", icon: "log", title: "Full Audit & Activity Logs", desc: "Every discovery scan, status change, match run, and notification is logged with timestamps and clear accountability." },
];

const SOURCES = [
  { name: "RemoteOK", kind: "api" },
  { name: "WeWorkRemotely", kind: "feed" },
  { name: "Remotive", kind: "api" },
  { name: "Arbeitnow", kind: "api" },
  { name: "Himalayas", kind: "api" },
  { name: "Jobicy", kind: "api" },
  { name: "Greenhouse", kind: "ats" },
  { name: "Lever", kind: "ats" },
  { name: "Ashby", kind: "ats" },
  { name: "SmartRecruiters", kind: "ats" },
  { name: "Workable", kind: "ats" },
  { name: "Career Pages", kind: "crawler" },
  { name: "RSS Feeds", kind: "feed" },
  { name: "Email Alerts (IMAP)", kind: "inbox" },
  { name: "LinkedIn", kind: "assisted" },
  { name: "Indeed", kind: "assisted" },
  { name: "Wellfound", kind: "assisted" },
  { name: "Manual Import", kind: "manual" },
];

const FAQS = [
  {
    q: "Does CareerBunker scrape LinkedIn, Indeed, or Wellfound?",
    a: "No. LinkedIn, Indeed, and Wellfound are strictly assisted sources: you can ingest official job-alert emails from your own IMAP inbox or import specific posting links manually. We never scrape closed platforms or run automated browser applying against them.",
  },
  {
    q: "Will AI fabricate experience, skills, or answers on my applications?",
    a: "Never. Resume tailoring only reorders, filters, and polishes facts that already exist in your profile. AI answer drafts and resume imports are always stored with verified=false and blocked by the verification gate until you explicitly review and confirm them.",
  },
  {
    q: "How does submission work if I enable approval or auto mode?",
    a: "Handoff mode works everywhere: CareerBunker prepares a complete packet so you apply on the employer's site and mark it submitted. Direct automated submission only runs via your own configured SMTP (for jobs with an apply email) or your own webhook endpoint—only when zero verification issues remain, match score clears your threshold, and you are under your daily cap.",
  },
  {
    q: "Do I need an external LLM API key to use CareerBunker?",
    a: "No. Matching, resume parsing, ATS scoring, answer matching, and cover letter drafting all include deterministic local engines. When an AI provider is enabled on the deployment, eligible plans can optionally use LLM enhancement.",
  },
  {
    q: "How are my credentials and personal data protected?",
    a: "Passwords are hashed, access tokens stay in memory with rotating httpOnly refresh cookies, and integration secrets (such as IMAP/SMTP passwords) are Fernet-encrypted and never returned in API responses. You can export all of your data as JSON or permanently delete your account at any time.",
  },
];

function publicHeader({ user, theme }) {
  return html`<header class="pub-header">
    <div class="pub-container pub-header-inner">
      <a class="pub-brand" href="/" aria-label="CareerBunker home">
        ${logoMark(26)}
        <span class="brand-text"><span class="wordmark">CAREER<b>BUNKER</b></span><span class="brand-tag">Command Center</span></span>
      </a>
      <nav class="pub-nav" aria-label="Primary">
        <a href="/#pipeline">Pipeline</a>
        <a href="/#features">Features</a>
        <a href="/#compliance">Compliance</a>
        <a href="/pricing">Pricing</a>
        <a href="/#faq">FAQ</a>
      </nav>
      <div class="pub-header-actions">
        <button class="icon-btn" data-action="toggleTheme" aria-label="Toggle color theme" title="Toggle theme">${icon(theme === "dark" ? "sun" : "moon", { size: 17 })}</button>
        ${user
          ? html`<a class="btn btn-primary btn-sm" href="/app">${icon("overview", { size: 15 })} Open dashboard</a>`
          : html`<a class="btn btn-ghost btn-sm" href="/login">Sign in</a><a class="btn btn-primary btn-sm" href="/register">Create account</a>`}
      </div>
    </div>
  </header>`;
}

export function publicFooter() {
  return html`<footer class="pub-footer">
    <div class="pub-container pub-footer-inner">
      <div class="row">
        ${logoMark(20)}
        <span class="mono tiny">CAREERBUNKER · YOUR CAREER COMMAND CENTER.</span>
      </div>
      <div class="pub-footer-links">
        <a href="/pricing">Pricing</a>
        <a href="/legal/terms">Terms of Service</a>
        <a href="/legal/privacy">Privacy Policy</a>
        <a href="/legal/acceptable-use">Acceptable Use</a>
        <a href="/login">Sign in</a>
      </div>
    </div>
  </footer>`;
}

function opsMockup() {
  return html`<div class="hero-console" aria-label="Illustrative CareerBunker operations console preview">
    <div class="console-bar">
      <span class="console-bar-left"><i class="live-dot"></i> CB-OPS · ILLUSTRATIVE QUEUE</span>
      <span>MODE: APPROVAL</span>
    </div>
    ${hazard()}
    <div class="console-body">
      <div class="console-stats">
        <div class="console-stat"><div class="console-stat-k">Sources</div><div class="console-stat-v">18</div></div>
        <div class="console-stat"><div class="console-stat-k">Match Axes</div><div class="console-stat-v accent">6</div></div>
        <div class="console-stat"><div class="console-stat-k">Gate Rule</div><div class="console-stat-v">VERIFIED</div></div>
      </div>
      <div class="console-queue">
        <div class="console-row highlight">
          <div>
            <div class="console-row-title">Staff Backend Engineer</div>
            <div class="console-row-sub">ATS: GREENHOUSE · REMOTE · HANDOFF READY</div>
          </div>
          <span class="console-score">92</span>
          <span class="badge badge-warning"><i class="dot"></i>Approve</span>
        </div>
        <div class="console-row">
          <div>
            <div class="console-row-title">Senior Platform Engineer</div>
            <div class="console-row-sub">API: REMOTIVE · REMOTE · TAILORED PDF</div>
          </div>
          <span class="console-score ok">86</span>
          <span class="badge badge-success"><i class="dot"></i>Verified</span>
        </div>
        <div class="console-row">
          <div>
            <div class="console-row-title">Principal Systems Developer</div>
            <div class="console-row-sub">INBOX: IMAP ALERT · MANUAL REVIEW</div>
          </div>
          <span class="console-score ok">79</span>
          <span class="badge badge-accent"><i class="dot"></i>Packet</span>
        </div>
      </div>
      <div class="console-gate">
        <span>VERIFICATION GATE</span>
        <strong>${icon("check", { size: 12 })} 0 UNVERIFIED FIELDS · READY</strong>
      </div>
    </div>
  </div>`;
}

function renderPlanCard(plan, user) {
  const isFeatured = plan.key === "pro";
  const lim = plan.limits || {};
  const price = plan.price_monthly ?? 0;
  return html`<article class="${cx("plan-card", isFeatured && "featured")}">
    <div class="row-between">
      <div>
        <div class="designation">${plan.key.toUpperCase()} TIER</div>
        <h3 style="font-size:21px;margin-top:4px">${plan.name}</h3>
      </div>
      ${isFeatured ? html`<span class="badge badge-accent">Recommended</span>` : ""}
    </div>
    <div class="plan-price">
      <strong>$${price}</strong>
      <span>/ month</span>
    </div>
    <div class="plan-limits">
      <div><b>${lim.resumes ?? "—"}</b>Resumes</div>
      <div><b>${lim.connections ?? "—"}</b>Connections</div>
      <div><b>${lim.applications_per_day ?? "—"}</b>Apps / day</div>
      <div><b>${lim.min_discovery_interval_minutes ? `${lim.min_discovery_interval_minutes}m` : "—"}</b>Min cadence</div>
    </div>
    <ul class="plan-features">
      ${(plan.features || []).map((f) => html`<li>${icon("check", { size: 15 })}<span>${f}</span></li>`)}
    </ul>
    <a class="${cx("btn btn-block", isFeatured ? "btn-primary" : "btn-secondary")}" href="${user ? "/app/settings" : "/register"}">
      ${user ? (user.plan === plan.key ? "Current plan" : "Manage in settings") : price === 0 ? "Start free" : `Choose ${plan.name}`}
    </a>
  </article>`;
}

export default function landing({ meta, user }) {
  const cachedMeta = store.get().meta;
  const scrollToTarget = () => {
    const hashId = location.hash ? location.hash.slice(1) : "";
    const targetId = meta?.section === "pricing" ? "pricing" : hashId;
    if (!targetId) return;
    setTimeout(() => {
      const el = document.getElementById(targetId);
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "start" });
        el.focus({ preventScroll: true });
      }
    }, 60);
  };

  return {
    state: {
      meta: cachedMeta || null,
      metaLoading: !cachedMeta,
      metaError: null,
      theme: store.get().theme,
      user,
    },
    async init(view) {
      scrollToTarget();
      try {
        const data = await api.get("/meta");
        store.set({ meta: data });
        view.set({ meta: data, metaLoading: false, metaError: null });
      } catch (err) {
        if (!view.state.meta) view.set({ metaLoading: false, metaError: err });
      }
      if (meta?.section === "pricing") scrollToTarget();
    },
    render(s) {
      const plans = s.meta?.plans || [];
      const sourcesCount = s.meta?.sources_count || SOURCES.length;
      const tagline = s.meta?.tagline || "Your Career Command Center.";
      return html`<div class="pub-wrap">
        ${publicHeader({ user: s.user, theme: s.theme })}

        <section class="pub-hero">
          <div class="pub-container hero-grid">
            <div class="hero-copy">
              <div class="hero-kicker"><i class="live-dot"></i> ${tagline}</div>
              <h1 class="hero-title">Command every job lead. <em>Ship only verified facts.</em></h1>
              <p class="hero-sub">CareerBunker is a 24/7 AI job discovery and application management platform. Poll compliant sources, score roles transparently, tailor resumes from real experience, and approve every application before it leaves your bunker.</p>
              <div class="hero-ctas">
                ${s.user
                  ? html`<a class="btn btn-primary btn-lg" href="/app">Open dashboard ${icon("arrowRight", { size: 16 })}</a><a class="btn btn-secondary btn-lg" href="/app/discovery">Job discovery</a>`
                  : html`<a class="btn btn-primary btn-lg" href="/register">Deploy your bunker ${icon("arrowRight", { size: 16 })}</a><a class="btn btn-secondary btn-lg" href="/pricing">View pricing</a>`}
              </div>
              <div class="hero-meta">
                <span>${icon("plug", { size: 14 })} ${sourcesCount} sources</span>
                <span>${icon("shield", { size: 14 })} No scraping of closed platforms</span>
                <span>${icon("checkCircle", { size: 14 })} Zero fabricated credentials</span>
              </div>
            </div>
            ${opsMockup()}
          </div>
        </section>

        <section class="sources-band" aria-label="Supported job sources">
          <div class="pub-container sources-band-inner">
            <div class="row-between row-wrap">
              <span class="designation">Supported Sources (${sourcesCount})</span>
              <span class="tiny mono muted">Solid: direct API / feed / ATS · Dashed: assisted email alert or manual link only</span>
            </div>
            <div class="sources-strip">
              ${SOURCES.map((src) => html`<span class="${cx("source-pill", src.kind === "assisted" && "assisted")}" title="${src.kind}"><i></i>${src.name}</span>`)}
            </div>
          </div>
        </section>

        <section id="pipeline" class="pub-section">
          <div class="pub-container">
            <div class="pub-section-head">
              <span class="designation">SEC-01 · Operating Loop</span>
              <h2>Discover → Match → Prepare → Approve → Track</h2>
              <p>A disciplined five-stage pipeline built to remove repetitive scouting while keeping your judgment, reputation, and factual accuracy completely under your control.</p>
            </div>
            <div class="pipeline-strip">
              ${PIPELINE.map((step) => html`<div class="pipeline-step">
                <div class="row-between">
                  <span class="pipeline-icon">${icon(step.icon, { size: 18 })}</span>
                  <span class="pipeline-num">STEP ${step.num}</span>
                </div>
                <h3>${step.title}</h3>
                <p>${step.desc}</p>
              </div>`)}
            </div>
          </div>
        </section>

        <section id="features" class="pub-section pub-section-alt">
          <div class="pub-container">
            <div class="pub-section-head">
              <span class="designation">SEC-02 · Arsenal</span>
              <h2>Twelve tactical subsystems in one workspace</h2>
              <p>Every tool shares one structured candidate dossier so your skills, work authorization, resumes, cover letters, and application answers stay synchronized.</p>
            </div>
            <div class="feature-grid">
              ${FEATURES.map((f) => html`<article class="feature-card">
                <div class="feature-head">
                  <span class="feature-icon">${icon(f.icon, { size: 16 })}</span>
                  <span class="feature-code">${f.code}</span>
                </div>
                <h3>${f.title}</h3>
                <p>${f.desc}</p>
              </article>`)}
            </div>
          </div>
        </section>

        <section id="compliance" class="pub-section">
          <div class="pub-container">
            <div class="pub-section-head">
              <span class="designation">SEC-03 · Trust & Compliance</span>
              <h2>Built for honest applications and compliant sourcing</h2>
              <p>CareerBunker deliberately refuses spam blasts, scraped logins, and hallucinated resumes. Your career record is protected by hard system gates.</p>
            </div>
            <div class="compliance-grid">
              <div class="compliance-card">
                ${icon("checkCircle", { size: 22 })}
                <div>
                  <h3>Verification-first data model</h3>
                  <p>Everything imported from a resume or drafted by AI is marked <code>verified=false</code>. Automated submission is blocked until you explicitly confirm each required field and answer.</p>
                </div>
              </div>
              <div class="compliance-card">
                ${icon("shield", { size: 22 })}
                <div>
                  <h3>Zero unauthorized scraping</h3>
                  <p>LinkedIn, Indeed, and Wellfound are assisted only—connect your own official alert emails over IMAP or paste job links manually. Public boards use documented APIs and feeds.</p>
                </div>
              </div>
              <div class="compliance-card">
                ${icon("lock", { size: 22 })}
                <div>
                  <h3>Encrypted integration secrets</h3>
                  <p>IMAP, SMTP, and webhook credentials are encrypted with Fernet at rest and masked out of every API response. Access tokens stay in memory with httpOnly refresh rotation.</p>
                </div>
              </div>
              <div class="compliance-card">
                ${icon("download", { size: 22 })}
                <div>
                  <h3>Portable data & clean exit</h3>
                  <p>Export your complete account JSON, ATS-safe text PDFs, DOCX resumes, and .ics interview invites at any time. Delete your account and associated records in one confirmed action.</p>
                </div>
              </div>
            </div>
          </div>
        </section>

        <section id="pricing" class="pub-section pub-section-alt" tabindex="-1">
          <div class="pub-container">
            <div class="pub-section-head">
              <span class="designation">SEC-04 · Access Tiers</span>
              <h2>Simple limits aligned to your search cadence</h2>
              <p>Plans and operational caps are loaded directly from the live platform specification. Start free on Recruit and scale only when you need faster scans or LLM enhancement.</p>
            </div>
            ${s.metaLoading
              ? html`<div class="loading-block"><span class="scanline"></span><span class="mono muted">LOADING PLANS…</span></div>`
              : plans.length
                ? html`<div class="pricing-grid">${plans.map((p) => renderPlanCard(p, s.user))}</div>`
                : html`<div class="callout callout-warning">${icon("alert", { size: 16 })}<div>Plan details are temporarily unavailable. ${s.metaError ? `(${s.metaError.message})` : ""} You can still <a class="link" href="/register">create an account</a> to view current limits in settings.</div></div>`}
          </div>
        </section>

        <section id="faq" class="pub-section">
          <div class="pub-container">
            <div class="pub-section-head">
              <span class="designation">SEC-05 · Field Manual</span>
              <h2>Frequently asked questions</h2>
            </div>
            <div class="faq-list">
              ${FAQS.map((item) => html`<details class="faq-item">
                <summary><span>${item.q}</span>${icon("plus", { size: 16 })}</summary>
                <p>${item.a}</p>
              </details>`)}
            </div>
          </div>
        </section>

        <section class="pub-cta">
          <div class="pub-container">
            <div class="designation" style="margin-bottom:10px">SEC-06 · Ready for Deployment</div>
            <h2>Take your job search off ad-hoc spreadsheets.</h2>
            <p>Import your existing resume, verify the facts that matter, connect your preferred sources, and let CareerBunker handle the scouting 24/7.</p>
            <div class="row" style="justify-content:center;flex-wrap:wrap">
              ${s.user
                ? html`<a class="btn btn-primary btn-lg" href="/app">Open dashboard ${icon("arrowRight", { size: 16 })}</a>`
                : html`<a class="btn btn-primary btn-lg" href="/register">Create free account ${icon("arrowRight", { size: 16 })}</a><a class="btn btn-secondary btn-lg" href="/login">Sign in</a>`}
            </div>
          </div>
        </section>

        ${publicFooter()}
      </div>`;
    },
    actions: {
      toggleTheme(e, el, view) {
        const next = store.get().theme === "dark" ? "light" : "dark";
        applyTheme(next);
        view.set({ theme: next });
      },
    },
  };
}
