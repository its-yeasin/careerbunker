"""Normalization helpers for job postings from heterogeneous APIs and feeds."""
from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Iterable, List, Optional, Sequence, Tuple

from app.db.core import iso
from app.integrations.sanitize import html_to_text, looks_like_html, sanitize_html, text_to_html

_CURRENCY_CODES = (
    ("CAD", ("ca$", "c$", "cad", "canadian dollar")),
    ("AUD", ("a$", "au$", "aud", "australian dollar")),
    ("NZD", ("nz$", "nzd")),
    ("SGD", ("s$", "sg$", "sgd")),
    ("HKD", ("hk$", "hkd")),
    ("MXN", ("mx$", "mxn")),
    ("EUR", ("€", "eur", "euro")),
    ("GBP", ("£", "gbp")),
    ("CHF", ("chf", "sfr")),
    ("INR", ("₹", "inr", "rs.")),
    ("JPY", ("¥", "jpy")),
    ("SEK", ("sek",)),
    ("NOK", ("nok",)),
    ("DKK", ("dkk",)),
    ("PLN", ("pln", "zł")),
    ("BRL", ("r$", "brl")),
    ("USD", ("$", "us$", "usd")),
)

_LEGAL_SUFFIX_RE = re.compile(
    r"\b(?:inc|incorporated|llc|ltd|limited|corp|corporation|co|gmbh|plc|sa|bv|ag|pte|pty)\b\.?",
    re.I,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_AMOUNT_RE = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*([kKmM])?")


def detect_currency(text: str, default: Optional[str] = None) -> Optional[str]:
    low = (text or "").lower()
    if not low:
        return default
    for code, markers in _CURRENCY_CODES:
        for m in markers:
            if m in ("$", "€", "£", "₹", "¥"):
                if m in low:
                    return code
            elif re.search(rf"(?<![a-z]){re.escape(m)}(?![a-z])", low):
                return code
    return default


def _detect_period(text: str) -> str:
    low = (text or "").lower()
    if re.search(r"(/\s*h(?:r|our)?\b|\bper\s+hour\b|\bhourly\b|\ban\s+hour\b)", low):
        return "hour"
    if re.search(r"(/\s*mo(?:nth)?\b|\bper\s+month\b|\bmonthly\b|\ba\s+month\b)", low):
        return "month"
    if re.search(r"(/\s*w(?:k|eek)?\b|\bper\s+week\b|\bweekly\b)", low):
        return "week"
    if re.search(r"(/\s*d(?:ay)?\b|\bper\s+day\b|\bdaily\b)", low):
        return "day"
    return "year"


def _annualize(amount: float, period: str) -> int:
    if period == "hour" and amount < 1000:
        amount *= 2080
    elif period == "day" and amount < 5000:
        amount *= 260
    elif period == "week" and amount < 15000:
        amount *= 52
    elif period == "month" and amount < 50000:
        amount *= 12
    return int(round(amount))


def _coerce_salary_num(value: Any, period: str = "year") -> Optional[int]:
    if value in (None, "", 0, "0", False):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        if num <= 0:
            return None
        if num < 300 and period == "year":
            # Bare small numbers like 120 from structured feeds often mean 120k or hourly; leave ambiguous small ints if < 1000?
            # If someone passes explicit hourly period, _annualize handles it.
            return _annualize(num, period) if num >= 10 else None
        return _annualize(num, period)
    return None


def parse_salary(
    value: Any,
    max_value: Any = None,
    currency: Optional[str] = None,
    period: Optional[str] = None,
) -> Tuple[Optional[int], Optional[int], Optional[str]]:
    """Parse salary strings or numeric bounds into annualized ``(min, max, currency)``.

    Handles ranges (``$120k - $160k``), currencies (``USD``, ``€``, ``£``),
    and hourly/monthly/weekly/daily rates.
    """
    # Structured numeric pair
    if isinstance(value, (int, float)) or isinstance(max_value, (int, float)):
        p = (period or "year").lower()
        if p.startswith("h"):
            p = "hour"
        elif p.startswith("m"):
            p = "month"
        elif p.startswith("w"):
            p = "week"
        elif p.startswith("d"):
            p = "day"
        else:
            p = "year"
        smin = _coerce_salary_num(value, p)
        smax = _coerce_salary_num(max_value, p)
        if smin and smax and smin > smax:
            smin, smax = smax, smin
        curr = currency.upper() if isinstance(currency, str) and currency.strip() else ("USD" if (smin or smax) else None)
        return smin, smax, curr

    text = str(value or "").strip()
    if not text:
        return None, None, None
    # Reject strings that clearly aren't compensation figures (e.g. "Competitive").
    if not re.search(r"\d", text):
        return None, None, None

    detected_currency = currency.upper() if currency else detect_currency(text, default=None)
    if detected_currency is None and re.search(r"(\$|usd|eur|gbp|cad|aud|chf|salary|yr|year|hr|hour|month)", text, re.I):
        detected_currency = detect_currency(text, default="USD")

    # Strip trailing parentheticals or years like "2026"
    cleaned = html.unescape(text)
    detected_period = period.lower() if period else _detect_period(cleaned)

    nums: List[int] = []
    # Check if range shares a trailing 'k' like "120-160k"
    shared_k = bool(re.search(r"\d\s*[-–—to]+\s*\d+(?:\.\d+)?\s*[kK]\b", cleaned))
    for match in _AMOUNT_RE.finditer(cleaned):
        raw_num = match.group(1).replace(",", "")
        suffix = (match.group(2) or "").lower()
        try:
            amount = float(raw_num)
        except ValueError:
            continue
        if suffix == "k":
            amount *= 1000
        elif suffix == "m":
            amount *= 1_000_000
        elif shared_k and amount < 1000:
            amount *= 1000
        # Skip obvious calendar years when currency/k isn't attached
        if not suffix and detected_period == "year" and 1990 <= amount <= 2040:
            continue
        annual = _annualize(amount, detected_period)
        if 1000 <= annual <= 10_000_000:
            nums.append(annual)

    if not nums:
        return None, None, None
    if len(nums) == 1:
        smin = smax = nums[0]
        if "+" in cleaned or "from" in cleaned.lower() or "min" in cleaned.lower():
            smax = None
        elif "up to" in cleaned.lower() or "max" in cleaned.lower():
            smin = None
    else:
        smin, smax = min(nums[0], nums[1]), max(nums[0], nums[1])
    if detected_currency is None:
        detected_currency = "USD"
    return smin, smax, detected_currency


def detect_remote_type(
    location: str = "",
    title: str = "",
    description: str = "",
    explicit_remote: Optional[bool] = None,
) -> str:
    """Return ``remote|hybrid|onsite|unknown``."""
    loc = (location or "").lower()
    tit = (title or "").lower()
    head = f"{tit} {loc}"

    if re.search(r"\bhybrid\b", head):
        return "hybrid"
    if explicit_remote is True:
        return "remote"
    if re.search(r"\b(remote|anywhere|worldwide|work from home|wfh|telecommute|distributed|fully remote|100% remote)\b", head):
        return "remote"
    if re.search(r"\b(on[\s-]?site|in[\s-]?office|office[\s-]?based)\b", head):
        return "onsite"

    desc = (description or "")[:1500].lower()
    if re.search(r"\bhybrid\b", desc) and re.search(r"\b(days?\s+(?:a|per)\s+week|in[\s-]?office|on[\s-]?site)\b", desc):
        return "hybrid"
    if re.search(r"\b(fully remote|100% remote|remote[\s-]first|work from anywhere|remote position|remote role)\b", desc):
        return "remote"
    if explicit_remote is False:
        return "onsite" if loc.strip() else "unknown"
    if loc.strip() and re.search(r",\s*[a-z]{2}\b|\b(city|usa|uk|canada|germany|france|london|berlin|new york|san francisco|toronto|austin|boston|chicago|seattle|amsterdam|paris|dublin|singapore|bangalore|dhaka)\b", loc):
        return "onsite"
    return "unknown"


def normalize_employment_type(value: Any) -> Optional[str]:
    if not value:
        return None
    if isinstance(value, (list, tuple)):
        value = " ".join(str(x) for x in value if x)
    low = str(value).strip().lower().replace("_", " ").replace("-", " ")
    if not low:
        return None
    if "intern" in low or "co op" in low:
        return "internship"
    if "part time" in low or "parttime" in low:
        return "part_time"
    if "freelance" in low:
        return "freelance"
    if "contract" in low or "contractor" in low or "c2c" in low or "b2b" in low:
        return "contract"
    if "temp" in low:
        return "temporary"
    if "full time" in low or "fulltime" in low or "permanent" in low or "regular" in low:
        return "full_time"
    return None


def extract_seniority(
    title: str = "",
    description: str = "",
    tags: Optional[Sequence[str]] = None,
) -> Optional[str]:
    """Classify role seniority from title (primarily) and tags."""
    tit = (title or "").lower()
    if re.search(r"\b(chief|cto|ceo|cpo|cfo|cio|vp|vice president|head of|svp|evp)\b", tit):
        return "executive"
    if re.search(r"\bdirector\b", tit):
        return "director"
    if re.search(r"\b(engineering manager|product manager|manager)\b", tit) and not re.search(r"\baccount manager\b", tit):
        return "manager"
    if re.search(r"\b(principal|distinguished|fellow)\b", tit):
        return "principal"
    if re.search(r"\bstaff\b", tit):
        return "staff"
    if re.search(r"\b(tech lead|team lead|lead|architect)\b", tit):
        return "lead"
    if re.search(r"\b(senior|sr\.?|iii|iv)\b", tit):
        return "senior"
    if re.search(r"\b(intern|internship|co[\s-]?op)\b", tit):
        return "intern"
    if re.search(r"\b(junior|jr\.?|entry[\s-]?level|associate|new grad|graduate|trainee)\b", tit):
        return "entry"
    if re.search(r"\b(mid[\s-]?level|intermediate|ii)\b", tit):
        return "mid"

    for tag in tags or []:
        t = str(tag).lower()
        if t in ("senior", "sr", "staff", "principal", "lead", "junior", "entry", "mid", "intern", "manager", "director"):
            return "entry" if t == "junior" else t

    desc = (description or "")[:1200].lower()
    if re.search(r"\b(8|9|10)\+?\s+years\b", desc):
        return "staff"
    if re.search(r"\b(5|6|7)\+?\s+years\b", desc):
        return "senior"
    if re.search(r"\b(2|3|4)\+?\s+years\b", desc):
        return "mid"
    if re.search(r"\b(0|1)\+?\s*[-–]\s*2\s+years\b|\bentry[\s-]?level\b", desc):
        return "entry"
    return None


def parse_date(value: Any) -> Optional[str]:
    """Parse ISO-8601, RFC 822/2822, or Unix epoch (s/ms) into ISO-8601 UTC."""
    if value in (None, "", False):
        return None
    if isinstance(value, datetime):
        return iso(value)
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts <= 0:
            return None
        if ts > 1_000_000_000_000:
            ts /= 1000.0
        try:
            return iso(datetime.fromtimestamp(ts, tz=timezone.utc))
        except (OSError, OverflowError, ValueError):
            return None

    s = str(value).strip()
    if not s:
        return None
    # Numeric string timestamp
    if re.fullmatch(r"\d{9,14}(?:\.\d+)?", s):
        return parse_date(float(s))

    # ISO-8601
    iso_candidate = s.replace("Z", "+00:00").replace("z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso_candidate)
        return iso(dt)
    except ValueError:
        pass
    # Common space-separated ISO "YYYY-MM-DD HH:MM:SS"
    if re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}", s):
        try:
            dt = datetime.fromisoformat(s[:19].replace(" ", "T"))
            return iso(dt)
        except ValueError:
            pass
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        try:
            dt = datetime.fromisoformat(s)
            return iso(dt)
        except ValueError:
            pass

    # RFC 822 / 2822 (RSS pubDate, email Date headers)
    try:
        dt = parsedate_to_datetime(s)
        if dt is not None:
            return iso(dt)
    except (TypeError, ValueError, IndexError):
        pass

    for fmt in ("%d %b %Y", "%b %d, %Y", "%B %d, %Y", "%Y/%m/%d", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            return iso(datetime.strptime(s, fmt).replace(tzinfo=timezone.utc))
        except ValueError:
            continue
    return None


def _norm_part(text: str, *, strip_suffix: bool = False) -> str:
    s = html.unescape(str(text or "")).lower()
    if strip_suffix:
        s = _LEGAL_SUFFIX_RE.sub(" ", s)
    s = _NON_ALNUM_RE.sub(" ", s).strip()
    return s


def fingerprint(company: str, title: str, location: str = "") -> str:
    """Stable deduplication fingerprint across job boards."""
    comp = _norm_part(company, strip_suffix=True)
    tit = _norm_part(title)
    loc = _norm_part(location)
    if loc in ("anywhere", "worldwide", "global", "remote worldwide", "remote anywhere"):
        loc = "remote"
    payload = f"{comp}|{tit}|{loc}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def prepare_description(raw: Optional[str]) -> Tuple[str, str]:
    """Return ``(plain_text, sanitized_html)`` from HTML or plain text."""
    if not raw:
        return "", ""
    val = str(raw)
    # Some ATS feeds (notably Greenhouse) return HTML entity-escaped twice.
    if "&lt;" in val and not looks_like_html(val):
        unescaped = html.unescape(val)
        if looks_like_html(unescaped):
            val = unescaped
    if looks_like_html(val):
        return html_to_text(val), sanitize_html(val)
    text = html.unescape(val).replace("\r", "").strip()
    return text, text_to_html(text)


def clean_tags(tags: Iterable[Any], limit: int = 25) -> List[str]:
    out: List[str] = []
    seen = set()
    for t in tags or []:
        s = str(t or "").strip()
        if not s or len(s) > 60:
            continue
        k = s.lower()
        if k not in seen:
            seen.add(k)
            out.append(s)
            if len(out) >= limit:
                break
    return out
