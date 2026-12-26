"""Base types for job discovery sources and submission channels."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class NormalizedJob:
    external_id: str
    title: str
    url: str
    company: str = ""
    apply_url: str = ""
    apply_email: str = ""
    apply_method: str = "external"  # external|email|ats
    company_url: str = ""
    company_logo: str = ""
    location: str = ""
    remote_type: str = "unknown"  # remote|hybrid|onsite|unknown
    employment_type: Optional[str] = None
    seniority: Optional[str] = None
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    salary_currency: Optional[str] = None
    description: str = ""
    description_html: str = ""
    tags: List[str] = field(default_factory=list)
    posted_at: Optional[str] = None
    expires_at: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict)
    source: Optional[str] = None


def parse_list_config(value: Any) -> List[str]:
    """Normalize a list config value from a list or comma/newline-separated string."""
    if not value:
        return []
    if isinstance(value, str):
        items = [p.strip() for chunk in value.splitlines() for p in chunk.split(",")]
    elif isinstance(value, (list, tuple, set)):
        items = [str(p).strip() for p in value]
    else:
        return []
    out: List[str] = []
    seen = set()
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def clean_url(value: Any) -> str:
    url = str(value or "").strip()
    if url.startswith(("http://", "https://")):
        return url
    return ""


class SourceAdapter:
    """Interface implemented by every job source and submission channel."""

    key: str = ""
    name: str = ""
    kind: str = "api"  # api|feed|ats|crawler|inbox|assisted|manual|channel
    description: str = ""
    website: str = ""
    compliance: str = ""
    supports_discovery: bool = True
    supports_apply: bool = False
    requires_config: bool = False
    config_schema: List[Dict[str, Any]] = []
    default_enabled: bool = False

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        raise NotImplementedError

    def test(self, config: Dict[str, Any], secrets: Dict[str, Any]) -> Dict[str, Any]:
        try:
            jobs = self.fetch(config or {}, secrets or {}, {}, {"test": True})
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "message": str(exc), "sample": []}
        sample = [
            {"title": j.title, "company": j.company, "url": j.url}
            for j in jobs[:5]
        ]
        if jobs:
            msg = f"Connected to {self.name} — found {len(jobs)} job{'s' if len(jobs) != 1 else ''}."
        else:
            msg = f"Connected to {self.name}, but no jobs were returned."
        return {"ok": True, "message": msg, "sample": sample}

    def info(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "kind": self.kind,
            "description": self.description,
            "website": self.website,
            "compliance": self.compliance,
            "supports_discovery": bool(self.supports_discovery),
            "supports_apply": bool(self.supports_apply),
            "requires_config": bool(self.requires_config),
            "config_schema": list(self.config_schema),
            "default_enabled": bool(self.default_enabled),
        }
