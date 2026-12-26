// Formatting helpers (dates, money, numbers, labels).

const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });

export function parseDate(v) {
  if (!v) return null;
  const d = v instanceof Date ? v : new Date(v.length === 10 ? `${v}T00:00:00` : v);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function timeAgo(v) {
  const d = parseDate(v);
  if (!d) return "—";
  const diff = (d.getTime() - Date.now()) / 1000;
  const abs = Math.abs(diff);
  if (abs < 45) return "just now";
  const units = [["year", 31536000], ["month", 2592000], ["week", 604800], ["day", 86400], ["hour", 3600], ["minute", 60]];
  for (const [unit, secs] of units) if (abs >= secs) return rtf.format(Math.round(diff / secs), unit);
  return rtf.format(Math.round(diff), "second");
}

export function fmtDate(v, opts = { month: "short", day: "numeric", year: "numeric" }) {
  const d = parseDate(v);
  return d ? d.toLocaleDateString(undefined, opts) : "—";
}

export function fmtDateTime(v) {
  const d = parseDate(v);
  return d ? d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "—";
}

export function fmtMonth(v) {
  const d = parseDate(v);
  return d ? d.toLocaleDateString(undefined, { month: "short", year: "numeric" }) : "";
}

/** Value for <input type="datetime-local"> from an ISO string. */
export function toLocalInput(v) {
  const d = parseDate(v);
  if (!d) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** ISO (UTC) from a datetime-local input value. */
export function fromLocalInput(v) {
  if (!v) return null;
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

export function money(amount, currency = "USD", compact = true) {
  if (amount === null || amount === undefined || amount === "") return "";
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: currency || "USD", maximumFractionDigits: 0, notation: compact && amount >= 10000 ? "compact" : "standard" }).format(amount);
  } catch {
    return `${currency || ""} ${Number(amount).toLocaleString()}`;
  }
}

export function salaryRange(min, max, currency) {
  if (!min && !max) return "";
  if (min && max && min !== max) return `${money(min, currency)} – ${money(max, currency)}`;
  return money(min || max, currency);
}

export const num = (n) => (n === null || n === undefined ? "—" : Number(n).toLocaleString());

export const pct = (n) => (n === null || n === undefined ? "—" : `${Math.round(n)}%`);

export const titleCase = (s) => String(s || "").replace(/[_-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

export const plural = (n, word, pluralWord) => `${num(n)} ${n === 1 ? word : pluralWord || `${word}s`}`;

export function truncate(s, n = 140) {
  s = String(s || "");
  return s.length > n ? `${s.slice(0, n - 1).trimEnd()}…` : s;
}

export function initials(name) {
  return String(name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0].toUpperCase()).join("") || "?";
}

export const STATUS_LABELS = {
  draft: "Draft", pending_approval: "Awaiting approval", approved: "Approved", submitting: "Submitting",
  needs_manual_action: "Ready to submit", submitted: "Submitted", failed: "Failed", interviewing: "Interviewing",
  offer: "Offer", accepted: "Accepted", rejected: "Rejected", withdrawn: "Withdrawn",
  new: "New", viewed: "Viewed", saved: "Saved", shortlisted: "Shortlisted", queued: "Queued", applied: "Applied",
  dismissed: "Dismissed", archived: "Archived",
};

export const statusLabel = (s) => STATUS_LABELS[s] || titleCase(s);
