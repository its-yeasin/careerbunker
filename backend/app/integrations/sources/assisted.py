"""Compliance-enforced assisted sources (LinkedIn, Indeed, Wellfound).

CareerBunker NEVER scrapes or automates applications on LinkedIn, Indeed,
Wellfound, or Glassdoor. Jobs from these platforms enter via official
job-alert emails (``email_alerts``) or manual user-submitted imports, and
applications are completed by the user via the guided handoff packet.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.integrations.base import NormalizedJob, SourceAdapter


class _AssistedAdapter(SourceAdapter):
    kind = "assisted"
    supports_discovery = False
    supports_apply = False
    requires_config = False
    default_enabled = False
    config_schema: List[Dict[str, Any]] = []

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        # Strictly non-scraping: never make outbound requests.
        return []

    def test(self, config: Dict[str, Any], secrets: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "ok": True,
            "message": (
                f"{self.name} is an assisted source. CareerBunker does not scrape or auto-apply on {self.name}. "
                "Enable Job Alert Emails (IMAP) or import links manually to track roles here."
            ),
            "sample": [],
        }


class LinkedInAdapter(_AssistedAdapter):
    key = "linkedin"
    name = "LinkedIn"
    description = "Track LinkedIn roles compliantly via official job-alert emails or manually imported links."
    website = "https://www.linkedin.com/jobs"
    compliance = "Assisted only — NO scraping and NO automated applying. Use Job Alert Emails (IMAP) or manual import, then apply via handoff packet."


class IndeedAdapter(_AssistedAdapter):
    key = "indeed"
    name = "Indeed"
    description = "Track Indeed openings via official job-alert emails or manually imported links."
    website = "https://www.indeed.com"
    compliance = "Assisted only — NO scraping and NO automated applying. Use Job Alert Emails (IMAP) or manual import, then apply via handoff packet."


class WellfoundAdapter(_AssistedAdapter):
    key = "wellfound"
    name = "Wellfound"
    description = "Track startup roles from Wellfound (AngelList) via official alert emails or manual imports."
    website = "https://wellfound.com/jobs"
    compliance = "Assisted only — NO scraping and NO automated applying. Use Job Alert Emails (IMAP) or manual import, then apply via handoff packet."
