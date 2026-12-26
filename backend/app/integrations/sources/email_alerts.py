"""Job-alert email ingestion adapter (IMAP4_SSL, stdlib only).

Reads the user's OWN mailbox for official job-alert emails from LinkedIn,
Indeed, Wellfound, Glassdoor, and ZipRecruiter — extracting job links, titles,
companies, and locations without scraping any job board.
"""
from __future__ import annotations

import email
import hashlib
import html
import imaplib
import re
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from email.message import Message
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlencode, urlparse, urlunparse

from app.integrations.base import NormalizedJob, SourceAdapter, clean_url
from app.integrations.normalize import (
    detect_remote_type,
    extract_seniority,
    parse_date,
    parse_salary,
    prepare_description,
)

JOB_ALERT_HOST_PATTERNS: List[Tuple[str, str]] = [
    ("linkedin.com", "linkedin"),
    ("indeed.com", "indeed"),
    ("wellfound.com", "wellfound"),
    ("angel.co", "wellfound"),
    ("glassdoor.com", "glassdoor"),
    ("ziprecruiter.com", "ziprecruiter"),
]

_JOB_LINK_RE = re.compile(
    r"(linkedin\.com/(?:comm/)?jobs/view/|"
    r"indeed\.com/(?:viewjob|rc/clk|pagead/clk|job/)|"
    r"wellfound\.com/(?:jobs|l/)|"
    r"glassdoor\.com/(?:job-listing|partner/jobListing)|"
    r"ziprecruiter\.com/(?:jobs|c/|k/))",
    re.I,
)

_SKIP_LINK_TEXT = {
    "view all", "see all", "see more", "unsubscribe", "manage alerts",
    "manage preferences", "edit alert", "help", "privacy", "terms",
    "sign in", "log in", "settings", "download", "open app", "view job",
    "apply", "apply now", "learn more", "here", "click here",
}

_KEEP_QUERY_KEYS = {"jk", "vjk", "joblistingid", "pos", "id", "job_id"}


def _decode_mime_header(value: Optional[str]) -> str:
    if not value:
        return ""
    parts: List[str] = []
    for chunk, charset in decode_header(value):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            parts.append(str(chunk))
    return "".join(parts).strip()


def _unwrap_url(raw_url: str) -> str:
    url = html.unescape(raw_url or "").strip()
    if not url.startswith(("http://", "https://")):
        return ""
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    # Common tracking redirects carry the real job link inside url/u/redirect params.
    for key in ("url", "u", "dest", "redirect", "target", "r"):
        vals = qs.get(key)
        if vals and vals[0].startswith(("http://", "https://")):
            inner = unquote(vals[0])
            if _JOB_LINK_RE.search(inner):
                parsed = urlparse(inner)
                qs = parse_qs(parsed.query)
                break
    # Drop noisy tracking parameters while keeping job identifiers.
    filtered_qs = {k: v for k, v in qs.items() if k.lower() in _KEEP_QUERY_KEYS}
    clean_query = urlencode(filtered_qs, doseq=True)
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", clean_query, ""))


def _detect_origin(text: str) -> str:
    low = (text or "").lower()
    for host, key in JOB_ALERT_HOST_PATTERNS:
        if host in low or key in low:
            return key
    return "email_alerts"


class _AlertLinkParser(HTMLParser):
    """Extract ``<a>`` links alongside nearby block text for company/location hints."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: List[Dict[str, str]] = []
        self._cur_href: Optional[str] = None
        self._cur_text: List[str] = []
        self._after_anchor_idx: Optional[int] = None
        self._after_buf: List[str] = []
        self._after_len = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t == "a":
            self._flush_after()
            href = dict(attrs).get("href") or ""
            self._cur_href = href
            self._cur_text = []
        elif t in ("br", "p", "div", "tr", "td", "li") and self._after_anchor_idx is not None:
            self._after_buf.append(" | ")
            self._after_len += 3

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "a" and self._cur_href is not None:
            text = re.sub(r"\s+", " ", "".join(self._cur_text)).strip()
            self.anchors.append({"href": self._cur_href, "text": text, "context": ""})
            self._after_anchor_idx = len(self.anchors) - 1
            self._after_buf = []
            self._after_len = 0
            self._cur_href = None
            self._cur_text = []
        elif t in ("tr", "li") and self._after_anchor_idx is not None:
            self._flush_after()

    def handle_data(self, data: str) -> None:
        if self._cur_href is not None:
            self._cur_text.append(data)
        elif self._after_anchor_idx is not None and self._after_len < 220:
            s = re.sub(r"\s+", " ", data).strip()
            if s:
                self._after_buf.append(s)
                self._after_len += len(s)

    def _flush_after(self) -> None:
        if self._after_anchor_idx is not None:
            ctx = re.sub(r"\s*\|\s*(\|\s*)+", " | ", " ".join(self._after_buf)).strip(" |")
            self.anchors[self._after_anchor_idx]["context"] = ctx[:240]
            self._after_anchor_idx = None
            self._after_buf = []
            self._after_len = 0

    def close(self) -> None:
        super().close()
        self._flush_after()


def _parse_company_location(context: str) -> Tuple[str, str]:
    if not context:
        return "", ""
    parts = [p.strip(" ·•-") for p in re.split(r"[|·•\n]+", context) if p.strip(" ·•-")]
    cleaned: List[str] = []
    for p in parts:
        low = p.lower()
        if any(skip in low for skip in ("easy apply", "apply now", "actively hiring", "be an early applicant", "posted", "days ago", "just posted")):
            continue
        if re.match(r"^\$?\d", p) and ("/" in p or "year" in low or "hour" in low or "k" in low):
            continue
        if len(p) > 80:
            continue
        cleaned.append(p)
    company = cleaned[0] if len(cleaned) >= 1 else ""
    location = cleaned[1] if len(cleaned) >= 2 else ""
    return company, location


def parse_alert_html(
    html_text: str,
    *,
    sender: str = "",
    subject: str = "",
    date_str: str = "",
) -> List[NormalizedJob]:
    """Extract NormalizedJob listings from an HTML job-alert email body."""
    parser = _AlertLinkParser()
    try:
        parser.feed(html_text or "")
        parser.close()
    except Exception:  # noqa: BLE001
        return []

    origin = _detect_origin(f"{sender} {subject}")
    posted = parse_date(date_str)
    jobs: List[NormalizedJob] = []
    seen_urls = set()

    for anchor in parser.anchors:
        raw_href = anchor["href"]
        unwrapped = _unwrap_url(raw_href)
        if not unwrapped or not _JOB_LINK_RE.search(unwrapped):
            continue
        norm_url = unwrapped.rstrip("/")
        if norm_url in seen_urls:
            continue
        title = anchor["text"].strip(" ·•-|")
        if not title or len(title) < 3 or len(title) > 180:
            continue
        if title.lower() in _SKIP_LINK_TEXT or title.lower().startswith(("http://", "https://")):
            continue
        seen_urls.add(norm_url)
        context = anchor.get("context") or ""
        company, location = _parse_company_location(context)
        # Some LinkedIn/Indeed links put "Title - Company - Location" in anchor text.
        if not company and " - " in title:
            chunks = [c.strip() for c in title.split(" - ") if c.strip()]
            if len(chunks) >= 2:
                title, company = chunks[0], chunks[1]
                if len(chunks) >= 3:
                    location = chunks[2]
        elif not company and " at " in title:
            left, right = title.rsplit(" at ", 1)
            if len(left) >= 4 and len(right) <= 60:
                title, company = left.strip(), right.strip()

        link_source = _detect_origin(norm_url)
        src_label = link_source if link_source != "email_alerts" else origin
        smin, smax, curr = parse_salary(context)
        desc_raw = f"Imported from {src_label.title()} job alert email: {subject}\n{company} — {location}\n{context}".strip()
        desc_text, desc_html = prepare_description(desc_raw)
        ext_id = hashlib.sha256(norm_url.encode("utf-8")).hexdigest()[:24]
        jobs.append(
            NormalizedJob(
                external_id=f"{src_label}:{ext_id}",
                title=title,
                company=company,
                url=clean_url(norm_url) or norm_url,
                apply_url=clean_url(norm_url) or norm_url,
                apply_method="external",
                location=location,
                remote_type=detect_remote_type(location, title, context),
                seniority=extract_seniority(title, context),
                salary_min=smin,
                salary_max=smax,
                salary_currency=curr,
                description=desc_text,
                description_html=desc_html,
                tags=[src_label, "email-alert"],
                posted_at=posted,
                raw={"origin": src_label, "sender": sender[:200], "subject": subject[:200]},
                source=src_label if src_label in ("linkedin", "indeed", "wellfound") else "email_alerts",
            )
        )
    return jobs


def _parse_alert_text(plain_text: str, *, sender: str = "", subject: str = "", date_str: str = "") -> List[NormalizedJob]:
    """Fallback parser for plain-text job-alert emails."""
    origin = _detect_origin(f"{sender} {subject}")
    posted = parse_date(date_str)
    lines = [ln.strip() for ln in (plain_text or "").splitlines()]
    jobs: List[NormalizedJob] = []
    seen = set()
    url_re = re.compile(r"(https?://\S+)")
    for idx, line in enumerate(lines):
        m = url_re.search(line)
        if not m:
            continue
        unwrapped = _unwrap_url(m.group(1).rstrip(").,;>"))
        if not unwrapped or not _JOB_LINK_RE.search(unwrapped):
            continue
        norm_url = unwrapped.rstrip("/")
        if norm_url in seen:
            continue
        prev = lines[idx - 1] if idx > 0 else ""
        before = line[: m.start()].strip(" -–—:")
        title = before if len(before) >= 4 else prev
        if not title or len(title) < 3:
            continue
        seen.add(norm_url)
        link_source = _detect_origin(norm_url)
        src_label = link_source if link_source != "email_alerts" else origin
        company, location = "", ""
        if " - " in title:
            parts = [p.strip() for p in title.split(" - ") if p.strip()]
            title = parts[0]
            company = parts[1] if len(parts) > 1 else ""
            location = parts[2] if len(parts) > 2 else ""
        ext_id = hashlib.sha256(norm_url.encode("utf-8")).hexdigest()[:24]
        desc_text, desc_html = prepare_description(f"Imported from {src_label.title()} job alert email: {subject}")
        jobs.append(
            NormalizedJob(
                external_id=f"{src_label}:{ext_id}",
                title=title[:180],
                company=company[:120],
                url=norm_url,
                apply_url=norm_url,
                apply_method="external",
                location=location[:120],
                remote_type=detect_remote_type(location, title, ""),
                seniority=extract_seniority(title),
                description=desc_text,
                description_html=desc_html,
                tags=[src_label, "email-alert"],
                posted_at=posted,
                raw={"origin": src_label, "sender": sender[:200], "subject": subject[:200]},
                source=src_label if src_label in ("linkedin", "indeed", "wellfound") else "email_alerts",
            )
        )
    return jobs


def parse_alert_email(raw_email: bytes | Message) -> List[NormalizedJob]:
    """Parse a raw RFC822 email message into NormalizedJob items."""
    msg = email.message_from_bytes(raw_email) if isinstance(raw_email, (bytes, bytearray)) else raw_email
    sender = _decode_mime_header(msg.get("From"))
    subject = _decode_mime_header(msg.get("Subject"))
    date_str = _decode_mime_header(msg.get("Date"))

    html_parts: List[str] = []
    text_parts: List[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            ctype = (part.get_content_type() or "").lower()
            disp = str(part.get("Content-Disposition") or "").lower()
            if "attachment" in disp:
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if ctype == "text/html":
                html_parts.append(decoded)
            elif ctype == "text/plain":
                text_parts.append(decoded)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if (msg.get_content_type() or "").lower() == "text/html":
                html_parts.append(decoded)
            else:
                text_parts.append(decoded)

    if html_parts:
        jobs = parse_alert_html("\n".join(html_parts), sender=sender, subject=subject, date_str=date_str)
        if jobs:
            return jobs
    if text_parts:
        return _parse_alert_text("\n".join(text_parts), sender=sender, subject=subject, date_str=date_str)
    return []


def _is_alert_message(sender: str, subject: str) -> bool:
    blob = f"{sender} {subject}".lower()
    if any(k in blob for k in ("linkedin", "indeed", "wellfound", "angellist", "glassdoor", "ziprecruiter")):
        return True
    if any(k in blob for k in ("job alert", "new jobs", "jobs for you", "recommended jobs", "daily job")):
        return True
    return False


class EmailAlertsAdapter(SourceAdapter):
    key = "email_alerts"
    name = "Job Alert Emails (IMAP)"
    kind = "inbox"
    description = "Ingest official job-alert emails from LinkedIn, Indeed, Wellfound, Glassdoor, and ZipRecruiter via your own IMAP inbox."
    website = ""
    compliance = "Reads only your authorized email inbox via IMAP. The compliant way to discover LinkedIn, Indeed, Wellfound, and Glassdoor alerts without scraping."
    supports_discovery = True
    supports_apply = False
    requires_config = True
    default_enabled = False
    config_schema = [
        {"key": "host", "label": "IMAP host", "type": "text", "required": True, "placeholder": "imap.gmail.com", "help": "Your email provider's IMAP server hostname.", "secret": False},
        {"key": "port", "label": "IMAP port", "type": "number", "required": False, "placeholder": "993", "help": "Usually 993 for IMAP over SSL/TLS.", "secret": False},
        {"key": "username", "label": "IMAP username / email", "type": "text", "required": True, "placeholder": "you@gmail.com", "help": "Account username or full email address.", "secret": False},
        {"key": "imap_password", "label": "IMAP password / app password", "type": "password", "required": True, "placeholder": "App-specific password", "help": "Stored encrypted (Fernet). Use an app password for Gmail/Outlook.", "secret": True},
        {"key": "folder", "label": "Mailbox folder", "type": "text", "required": False, "placeholder": "INBOX", "help": "Folder or label containing job alerts (e.g. INBOX or Jobs).", "secret": False},
        {"key": "lookback_days", "label": "Lookback days", "type": "number", "required": False, "placeholder": "7", "help": "Scan alert emails received in the past N days.", "secret": False},
        {"key": "ssl", "label": "Use SSL/TLS", "type": "bool", "required": False, "placeholder": "", "help": "Recommended (enabled by default).", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        host = str(config.get("host") or "").strip()
        username = str(config.get("username") or "").strip()
        password = str(secrets.get("imap_password") or "").strip()
        if not host or not username or not password:
            raise ValueError("IMAP host, username, and imap_password secret are required.")
        try:
            port = int(config.get("port") or 993)
        except (TypeError, ValueError):
            port = 993
        folder = str(config.get("folder") or "INBOX").strip() or "INBOX"
        use_ssl = bool(config.get("ssl", True))
        try:
            lookback = max(1, min(60, int(config.get("lookback_days") or 7)))
        except (TypeError, ValueError):
            lookback = 7
        max_messages = 10 if (ctx and ctx.get("test")) else 50
        since_str = (datetime.now(timezone.utc) - timedelta(days=lookback)).strftime("%d-%b-%Y")

        client = imaplib.IMAP4_SSL(host, port) if use_ssl else imaplib.IMAP4(host, port)
        jobs: List[NormalizedJob] = []
        seen_ids = set()
        try:
            client.login(username, password)
            status, _ = client.select(folder, readonly=True)
            if status != "OK":
                raise RuntimeError(f"Could not open mailbox folder '{folder}'.")
            status, data = client.search(None, f'(SINCE "{since_str}")')
            if status != "OK" or not data or not data[0]:
                return []
            msg_ids = data[0].split()[-max_messages:]
            for msg_id in reversed(msg_ids):
                st, fetched = client.fetch(msg_id, "(RFC822)")
                if st != "OK" or not fetched:
                    continue
                raw_bytes = None
                for part in fetched:
                    if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
                        raw_bytes = part[1]
                        break
                if not raw_bytes:
                    continue
                msg = email.message_from_bytes(raw_bytes)
                sender = _decode_mime_header(msg.get("From"))
                subject = _decode_mime_header(msg.get("Subject"))
                if not _is_alert_message(sender, subject):
                    continue
                for job in parse_alert_email(msg):
                    if job.external_id in seen_ids:
                        continue
                    seen_ids.add(job.external_id)
                    jobs.append(job)
        finally:
            try:
                client.logout()
            except Exception:  # noqa: BLE001
                pass
        return jobs

    def test(self, config: Dict[str, Any], secrets: Dict[str, Any]) -> Dict[str, Any]:
        host = str((config or {}).get("host") or "").strip()
        username = str((config or {}).get("username") or "").strip()
        password = str((secrets or {}).get("imap_password") or "").strip()
        if not host or not username or not password:
            return {"ok": False, "message": "IMAP host, username, and password are required.", "sample": []}
        try:
            jobs = self.fetch(config, secrets, {}, {"test": True})
            sample = [{"title": j.title, "company": j.company, "url": j.url} for j in jobs[:5]]
            return {
                "ok": True,
                "message": f"IMAP login succeeded — parsed {len(jobs)} alert job{'s' if len(jobs) != 1 else ''}.",
                "sample": sample,
            }
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "message": f"IMAP connection failed: {exc}", "sample": []}
