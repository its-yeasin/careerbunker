"""File storage: local filesystem or any S3-compatible object store (AWS S3, R2, MinIO, B2).

S3 requests are signed with AWS Signature V4 using only the standard library.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
import os
import re
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from app.core import http
from app.core.config import settings
from app.core.errors import AppError
from app.db import Session

ALLOWED_UPLOAD_TYPES = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "text/plain": ".txt",
    "text/markdown": ".md",
    "application/rtf": ".rtf",
}


def _safe_name(filename: str) -> str:
    base = os.path.basename(filename or "file")
    base = re.sub(r"[^A-Za-z0-9._ -]+", "_", base).strip() or "file"
    return base[:150]


# ── Local backend ───────────────────────────────────────────────────────────
def _local_path(key: str) -> Path:
    root = Path(settings.storage_local_path).resolve()
    path = (root / key).resolve()
    if root not in path.parents:
        raise AppError("Invalid storage key")
    return path


# ── S3 backend (SigV4) ──────────────────────────────────────────────────────
def _s3_endpoint() -> str:
    if settings.s3_endpoint_url:
        return settings.s3_endpoint_url.rstrip("/") + f"/{settings.s3_bucket}"
    return f"https://{settings.s3_bucket}.s3.{settings.s3_region}.amazonaws.com"


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _s3_request(method: str, key: str, body: bytes = b"", content_type: Optional[str] = None) -> http.Response:
    url = f"{_s3_endpoint()}/{urllib.parse.quote(key)}"
    parsed = urllib.parse.urlparse(url)
    now = _dt.datetime.now(_dt.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    datestamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(body).hexdigest()
    headers = {"host": parsed.netloc, "x-amz-content-sha256": payload_hash, "x-amz-date": amz_date}
    if content_type:
        headers["content-type"] = content_type
    signed_headers = ";".join(sorted(headers))
    canonical_headers = "".join(f"{k}:{headers[k]}\n" for k in sorted(headers))
    canonical_request = "\n".join([method, parsed.path or "/", "", canonical_headers, signed_headers, payload_hash])
    scope = f"{datestamp}/{settings.s3_region}/s3/aws4_request"
    string_to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical_request.encode()).hexdigest()])
    k = _sign(("AWS4" + (settings.s3_secret_access_key or "")).encode(), datestamp)
    k = _sign(k, settings.s3_region)
    k = _sign(k, "s3")
    k = _sign(k, "aws4_request")
    signature = hmac.new(k, string_to_sign.encode(), hashlib.sha256).hexdigest()
    headers["Authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={settings.s3_access_key_id}/{scope}, SignedHeaders={signed_headers}, Signature={signature}"
    )
    headers.pop("host")
    return http.request(method, url, headers=headers, data=body if method in ("PUT", "POST") else None, retries=2, max_bytes=100 * 1024 * 1024)


# ── Public API ──────────────────────────────────────────────────────────────
def save_bytes(
    db: Session,
    *,
    user_id: Optional[str],
    kind: str,
    filename: str,
    content: bytes,
    content_type: str,
) -> Dict[str, Any]:
    if len(content) > settings.max_upload_mb * 1024 * 1024:
        raise AppError(f"File exceeds the {settings.max_upload_mb} MB limit.", code="file_too_large", status_code=413)
    safe = _safe_name(filename)
    key = f"{user_id or 'system'}/{kind}/{uuid.uuid4().hex}-{safe}"
    backend = settings.storage_backend
    if backend == "s3":
        _s3_request("PUT", key, content, content_type)
    else:
        path = _local_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        backend = "local"
    return db.insert(
        "stored_files",
        {
            "user_id": user_id,
            "kind": kind,
            "filename": safe,
            "content_type": content_type,
            "size_bytes": len(content),
            "storage_backend": backend,
            "storage_key": key,
            "sha256": hashlib.sha256(content).hexdigest(),
        },
    )  # type: ignore[return-value]


def read_bytes(file_row: Dict[str, Any]) -> bytes:
    if file_row["storage_backend"] == "s3":
        return _s3_request("GET", file_row["storage_key"]).body
    return _local_path(file_row["storage_key"]).read_bytes()


def delete_object(file_row: Dict[str, Any]) -> None:
    try:
        if file_row["storage_backend"] == "s3":
            _s3_request("DELETE", file_row["storage_key"])
        else:
            p = _local_path(file_row["storage_key"])
            if p.exists():
                p.unlink()
    except Exception:  # best effort
        pass


def guess_type(filename: str, declared: Optional[str]) -> str:
    name = (filename or "").lower()
    if name.endswith(".pdf"):
        return "application/pdf"
    if name.endswith(".docx"):
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if name.endswith(".md"):
        return "text/markdown"
    if name.endswith(".txt"):
        return "text/plain"
    if name.endswith(".rtf"):
        return "application/rtf"
    return declared or "application/octet-stream"
