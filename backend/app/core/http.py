"""Polite outbound HTTP client for job discovery and AI providers (stdlib only).

* Identifies itself with a descriptive User-Agent.
* Honors robots.txt for HTML page fetches (``respect_robots=True``).
* Retries transient failures with exponential backoff.
* Enforces response size limits.
"""
from __future__ import annotations

import gzip
import json
import logging
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import zlib
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional

from app.core.config import settings

log = logging.getLogger(__name__)

MAX_BYTES = 15 * 1024 * 1024
_robots_cache: Dict[str, "tuple[float, urllib.robotparser.RobotFileParser]"] = {}
_ssl_ctx = ssl.create_default_context()


class HttpError(Exception):
    def __init__(self, message: str, status: Optional[int] = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


class RobotsDisallowed(HttpError):
    pass


@dataclass
class Response:
    status: int
    headers: Mapping[str, str]
    body: bytes
    url: str

    @property
    def text(self) -> str:
        ctype = self.headers.get("content-type", "")
        charset = "utf-8"
        if "charset=" in ctype:
            charset = ctype.split("charset=", 1)[1].split(";")[0].strip() or "utf-8"
        try:
            return self.body.decode(charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.text)


def _decompress(body: bytes, encoding: str) -> bytes:
    encoding = (encoding or "").lower()
    if encoding == "gzip":
        return gzip.decompress(body)
    if encoding == "deflate":
        try:
            return zlib.decompress(body)
        except zlib.error:
            return zlib.decompress(body, -zlib.MAX_WBITS)
    return body


def robots_allowed(url: str, user_agent: Optional[str] = None) -> bool:
    parsed = urllib.parse.urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    cached = _robots_cache.get(base)
    now = time.time()
    if cached and now - cached[0] < 3600:
        parser = cached[1]
    else:
        parser = urllib.robotparser.RobotFileParser()
        try:
            resp = request("GET", base + "/robots.txt", respect_robots=False, retries=0, timeout=10)
            if resp.status >= 400:
                parser.parse([])  # no robots.txt → allowed
            else:
                parser.parse(resp.text.splitlines())
        except HttpError as exc:
            if exc.status and 400 <= exc.status < 500:
                parser.parse([])
            else:
                parser.parse(["User-agent: *", "Disallow: /"])  # unreachable → be conservative
        _robots_cache[base] = (now, parser)
    return parser.can_fetch(user_agent or "CareerBunkerBot", url)


def request(
    method: str,
    url: str,
    *,
    params: Optional[Mapping[str, Any]] = None,
    headers: Optional[Mapping[str, str]] = None,
    json_body: Any = None,
    data: Optional[bytes] = None,
    timeout: Optional[float] = None,
    retries: int = 2,
    respect_robots: bool = False,
    max_bytes: int = MAX_BYTES,
) -> Response:
    if params:
        sep = "&" if "?" in url else "?"
        url = url + sep + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)
    if respect_robots and not robots_allowed(url):
        raise RobotsDisallowed(f"robots.txt disallows fetching {url}")
    hdrs = {
        "User-Agent": settings.http_user_agent,
        "Accept": "application/json, text/html;q=0.9, application/xml;q=0.8, */*;q=0.5",
        "Accept-Encoding": "gzip, deflate",
    }
    if headers:
        hdrs.update(headers)
    body = data
    if json_body is not None:
        body = json.dumps(json_body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    attempt = 0
    last_exc: Optional[Exception] = None
    while attempt <= retries:
        req = urllib.request.Request(url, data=body, headers=hdrs, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=timeout or settings.http_timeout_seconds, context=_ssl_ctx) as resp:
                raw = resp.read(max_bytes + 1)
                if len(raw) > max_bytes:
                    raise HttpError(f"Response from {url} exceeds {max_bytes} bytes")
                headers_l = {k.lower(): v for k, v in resp.headers.items()}
                raw = _decompress(raw, headers_l.get("content-encoding", ""))
                return Response(status=resp.status, headers=headers_l, body=raw, url=resp.geturl())
        except urllib.error.HTTPError as exc:
            try:
                err_body = _decompress(exc.read(65536), exc.headers.get("Content-Encoding", "")).decode("utf-8", "replace")
            except Exception:
                err_body = ""
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries:
                retry_after = exc.headers.get("Retry-After")
                delay = float(retry_after) if retry_after and retry_after.isdigit() else 1.5 * (2**attempt)
                time.sleep(min(delay, 20))
                attempt += 1
                last_exc = exc
                continue
            raise HttpError(f"HTTP {exc.code} from {url}", status=exc.code, body=err_body) from exc
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, ssl.SSLError) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(1.5 * (2**attempt))
                attempt += 1
                continue
            raise HttpError(f"Network error fetching {url}: {getattr(exc, 'reason', exc)}") from exc
    raise HttpError(f"Failed to fetch {url}: {last_exc}")


def get_json(url: str, **kw) -> Any:
    return request("GET", url, **kw).json()


def get_text(url: str, **kw) -> str:
    return request("GET", url, **kw).text


def post_json(url: str, payload: Any, **kw) -> Any:
    return request("POST", url, json_body=payload, **kw).json()
