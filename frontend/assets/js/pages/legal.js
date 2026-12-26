// Legal documents (/legal/terms, /legal/privacy, /legal/acceptable-use).
import { cx, html } from "../lib/dom.js";
import { applyTheme, store } from "../lib/store.js";
import { icon, logoMark } from "../components/icons.js";
import { publicFooter } from "./landing.js";

const DOCS = {
  terms: {
    code: "LEGAL-01",
    title: "Terms of Service",
    updated: "December 2026",
    sections: [
      {
        h: "1. Service Scope",
        p: [
          "CareerBunker provides a multi-tenant career operations workspace for discovering publicly listed job postings, organizing candidate dossier records, scoring role alignment, preparing resumes and cover letters, and tracking application activity.",
          "CareerBunker does not guarantee interviews, job offers, or employer responses. You remain solely responsible for reviewing and confirming every document, answer, and external submission made on your behalf.",
        ],
      },
      {
        h: "2. Account Security & Eligibility",
        p: [
          "You must provide accurate registration details and safeguard your account credentials. Sessions use rotating refresh tokens and may be revoked at any time from Account Settings.",
          "Accounts are scoped strictly per user. Attempting to inspect, modify, or disrupt another tenant's records or platform workers is strictly prohibited.",
        ],
      },
      {
        h: "3. Verification Responsibility",
        p: [
          "Data extracted from uploaded resumes or drafted by local/LLM helpers is stored as unverified by default. When you mark a profile field, profile entry, or answer library record as verified, you affirm that the statement is truthful and accurate.",
          "Enabling automated submission modes (email via your own SMTP or webhook to your own endpoint) requires explicit acknowledgment and enforces daily caps, score thresholds, and verification gates.",
        ],
      },
      {
        h: "4. Plans, Limits & Availability",
        p: [
          "Operational limits (such as resume count, daily AI generations, connection count, daily application caps, and minimum discovery interval) are governed by your active plan (Recruit, Operator, or Command).",
          "We may apply rate limits or temporarily pause background tasks during maintenance windows to protect platform stability and third-party API health.",
        ],
      },
      {
        h: "5. Intellectual Property & Exports",
        p: [
          "You retain full ownership of your candidate profile, resumes, cover letters, answer library entries, and uploaded files. You grant CareerBunker a limited license to process that data solely to deliver the features you enable.",
          "You may export your account data in JSON format and download documents in PDF, DOCX, TXT, Markdown, or JSON formats at any time.",
        ],
      },
      {
        h: "6. Termination",
        p: [
          "You may delete your account permanently through Account Settings after confirming your password and typing DELETE. Deletion removes your personal records, stored files, sessions, and scheduled automation tasks.",
        ],
      },
    ],
  },
  privacy: {
    code: "LEGAL-02",
    title: "Privacy Policy",
    updated: "December 2026",
    sections: [
      {
        h: "1. Data We Collect",
        list: [
          "Account identity: email address, full name, password hash, timezone, plan tier, and login/session metadata (IP address and user agent).",
          "Candidate dossier: resume uploads, parsed text previews, contact info, work experience, education, skills, projects, certifications, work authorization, salary expectations, and languages.",
          "Job & application records: discovered jobs, match scores, labels, notes, tailored resumes, cover letters, answer library entries, interview schedules, offers, and activity logs.",
          "Integration settings: configured job source options and Fernet-encrypted credentials (for example, IMAP/SMTP passwords or webhook secrets) when you choose to connect them.",
        ],
      },
      {
        h: "2. How We Use Your Data",
        p: [
          "Your dossier and preferences are used exclusively to discover relevant jobs, compute match breakdowns, generate ATS checks, draft requested documents or answers, deliver notifications you enable, and operate your application pipeline.",
          "We do not sell your personal information, sell resume databases to recruiters, or use your private candidate records to advertise third-party products.",
        ],
      },
      {
        h: "3. Security Controls",
        list: [
          "Tenant isolation: every user-scoped API query filters strictly by your authenticated user ID.",
          "Secret protection: integration passwords are encrypted at rest with Fernet and never returned by API endpoints.",
          "Token handling: short-lived access tokens stay in browser memory while refresh sessions use httpOnly cookies.",
          "Sanitized HTML: imported job descriptions are sanitized server-side before rendering.",
        ],
      },
      {
        h: "4. External Providers & AI Processing",
        p: [
          "CareerBunker runs core matching, parsing, ATS checking, and drafting locally. If an external LLM provider is enabled by the deployment operator and activated in your settings, only the relevant context required to fulfill your request (such as profile facts and the target job description) is sent for processing.",
          "When you connect public job boards, IMAP alert inboxes, SMTP servers, or webhook endpoints, requests are sent directly to those destinations using your configured settings.",
        ],
      },
      {
        h: "5. Retention, Export & Deletion",
        p: [
          "Your data remains stored while your account is active so your application history and audit logs stay intact. You can request a full JSON archive via Account Settings (GET /api/auth/export) or permanently erase your account and records via DELETE /api/auth/me.",
        ],
      },
    ],
  },
  "acceptable-use": {
    code: "LEGAL-03",
    title: "Acceptable Use Policy",
    updated: "December 2026",
    sections: [
      {
        h: "1. Honest Representation",
        p: [
          "You may only use CareerBunker to submit truthful, accurate information representing yourself. Using the platform to fabricate employment history, academic credentials, work authorization, or identity details is prohibited.",
        ],
      },
      {
        h: "2. Compliant Job Sourcing",
        list: [
          "Use public APIs, RSS feeds, public ATS endpoints (Greenhouse, Lever, Ashby, SmartRecruiters, Workable), authorized career pages, and your own IMAP job-alert emails.",
          "Do not attempt to scrape, reverse-engineer, bypass bot protections, or automate credentialed logins against LinkedIn, Indeed, Wellfound, or any platform whose terms prohibit automated access.",
          "Respect target websites' rate limits and terms when using custom RSS, career page, or URL import features.",
        ],
      },
      {
        h: "3. Anti-Spam & Automated Submission Rules",
        p: [
          "Mass unsolicited emailing or indiscriminate application spraying undermines both candidates and hiring teams. CareerBunker enforces daily caps, match-score thresholds, and explicit user acknowledgments on automated dispatch.",
          "Do not configure webhooks or SMTP delivery to send deceptive, abusive, repetitive, or bulk unsolicited messages to employers or third parties.",
        ],
      },
      {
        h: "4. Platform Integrity",
        list: [
          "Do not upload malware, oversized payloads, or crafted files intended to exploit document parsing.",
          "Do not attempt to access admin endpoints, circumvent plan metering, exhaust background worker queues, or probe other users' data.",
          "Violations may result in rate limiting, disabled automation, or account suspension.",
        ],
      },
    ],
  },
};

export default function legal({ params, user }) {
  const docKey = DOCS[params.doc] ? params.doc : "terms";
  const doc = DOCS[docKey];
  return {
    state: { theme: store.get().theme },
    render(s) {
      return html`<div class="pub-wrap">
        <header class="pub-header">
          <div class="pub-container pub-header-inner">
            <a class="pub-brand" href="/" aria-label="CareerBunker home">
              ${logoMark(24)}
              <span class="brand-text"><span class="wordmark">CAREER<b>BUNKER</b></span><span class="brand-tag">Legal</span></span>
            </a>
            <div class="pub-header-actions">
              <button class="icon-btn" data-action="toggleTheme" aria-label="Toggle theme">${icon(s.theme === "dark" ? "sun" : "moon", { size: 17 })}</button>
              <a class="btn btn-secondary btn-sm" href="${user ? "/app" : "/"}">${user ? "Open dashboard" : "Back to home"}</a>
            </div>
          </div>
        </header>

        <div class="pub-container legal-shell" style="flex:1">
          <nav class="legal-nav" aria-label="Legal documents">
            <a href="/legal/terms" class="${cx(docKey === "terms" && "active")}">Terms of Service</a>
            <a href="/legal/privacy" class="${cx(docKey === "privacy" && "active")}">Privacy Policy</a>
            <a href="/legal/acceptable-use" class="${cx(docKey === "acceptable-use" && "active")}">Acceptable Use</a>
          </nav>

          <article class="legal-body">
            <div>
              <div class="designation">${doc.code} · UPDATED ${doc.updated.toUpperCase()}</div>
              <h1 style="font-size:32px;margin-top:8px">${doc.title}</h1>
            </div>
            ${!DOCS[params.doc] ? html`<div class="callout callout-warning">${icon("info", { size: 16 })}<div>Document "${params.doc}" was not found. Showing Terms of Service.</div></div>` : ""}
            ${doc.sections.map((sec) => html`<section>
              <h2>${sec.h}</h2>
              ${(sec.p || []).map((line) => html`<p>${line}</p>`)}
              ${sec.list ? html`<ul>${sec.list.map((li) => html`<li>${li}</li>`)}</ul>` : ""}
            </section>`)}
          </article>
        </div>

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
