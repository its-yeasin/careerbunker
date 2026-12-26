"""We Work Remotely RSS feed adapter."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.core import http
from app.integrations.base import NormalizedJob, SourceAdapter, clean_url, parse_list_config
from app.integrations.sources.rss import parse_feed_xml

DEFAULT_FEEDS = ["https://weworkremotely.com/remote-jobs.rss"]


class WeWorkRemotelyAdapter(SourceAdapter):
    key = "weworkremotely"
    name = "We Work Remotely"
    kind = "feed"
    description = "Official RSS feeds of curated remote engineering, design, product, and marketing jobs."
    website = "https://weworkremotely.com"
    compliance = "Official public RSS syndication feed. Links back to the original listing."
    supports_discovery = True
    supports_apply = False
    requires_config = False
    default_enabled = True
    config_schema = [
        {"key": "feeds", "label": "RSS feed URLs", "type": "list", "required": False, "placeholder": "https://weworkremotely.com/categories/remote-programming-jobs.rss", "help": "Optional category feeds (defaults to all remote jobs).", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        feeds = [u for u in parse_list_config(config.get("feeds")) if clean_url(u)] or DEFAULT_FEEDS
        jobs: List[NormalizedJob] = []
        seen = set()
        last_err: Optional[Exception] = None
        for feed_url in feeds[:10]:
            try:
                xml_text = http.get_text(feed_url)
                parsed = parse_feed_xml(xml_text, feed_url, split_company=True)
                for job in parsed:
                    if job.external_id in seen:
                        continue
                    seen.add(job.external_id)
                    if not job.location:
                        job.location = "Remote"
                    job.remote_type = "remote"
                    jobs.append(job)
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        if not jobs and last_err is not None:
            raise last_err
        return jobs
