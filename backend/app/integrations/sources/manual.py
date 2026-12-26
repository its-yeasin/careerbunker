"""Manual / user-imported job source adapter."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.integrations.base import NormalizedJob, SourceAdapter


class ManualAdapter(SourceAdapter):
    key = "manual"
    name = "Manual / Imported Links"
    kind = "manual"
    description = "Jobs added directly by you via URL import or manual entry."
    website = ""
    compliance = "User-supplied data only. Never performs unsolicited crawling."
    supports_discovery = False
    supports_apply = False
    requires_config = False
    default_enabled = False
    config_schema = []

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        return []

    def test(self, config: Dict[str, Any], secrets: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "ok": True,
            "message": "Manual import is always ready. Use Import Job on the Jobs page to add any link or posting.",
            "sample": [],
        }
