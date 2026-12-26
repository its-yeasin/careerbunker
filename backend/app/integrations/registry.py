"""Central registry of all job discovery sources and submission channels."""
from __future__ import annotations

from typing import Dict, List, Optional

from app.integrations.base import SourceAdapter
from app.integrations.sources.arbeitnow import ArbeitnowAdapter
from app.integrations.sources.ashby import AshbyAdapter
from app.integrations.sources.assisted import IndeedAdapter, LinkedInAdapter, WellfoundAdapter
from app.integrations.sources.career_pages import CareerPagesAdapter
from app.integrations.sources.channels import EmailSmtpChannel, WebhookSubmitChannel
from app.integrations.sources.email_alerts import EmailAlertsAdapter
from app.integrations.sources.greenhouse import GreenhouseAdapter
from app.integrations.sources.himalayas import HimalayasAdapter
from app.integrations.sources.jobicy import JobicyAdapter
from app.integrations.sources.lever import LeverAdapter
from app.integrations.sources.manual import ManualAdapter
from app.integrations.sources.remoteok import RemoteOKAdapter
from app.integrations.sources.remotive import RemotiveAdapter
from app.integrations.sources.rss import RSSAdapter
from app.integrations.sources.smartrecruiters import SmartRecruitersAdapter
from app.integrations.sources.weworkremotely import WeWorkRemotelyAdapter
from app.integrations.sources.workable import WorkableAdapter

_ADAPTERS: List[SourceAdapter] = [
    RemoteOKAdapter(),
    WeWorkRemotelyAdapter(),
    RemotiveAdapter(),
    ArbeitnowAdapter(),
    HimalayasAdapter(),
    JobicyAdapter(),
    GreenhouseAdapter(),
    LeverAdapter(),
    AshbyAdapter(),
    SmartRecruitersAdapter(),
    WorkableAdapter(),
    CareerPagesAdapter(),
    RSSAdapter(),
    EmailAlertsAdapter(),
    LinkedInAdapter(),
    IndeedAdapter(),
    WellfoundAdapter(),
    ManualAdapter(),
    EmailSmtpChannel(),
    WebhookSubmitChannel(),
]

SOURCES: Dict[str, SourceAdapter] = {a.key: a for a in _ADAPTERS}


def get_source(key: str) -> Optional[SourceAdapter]:
    return SOURCES.get((key or "").strip().lower())


def catalog(*, include_channels: bool = True) -> List[Dict]:
    items = []
    for adapter in _ADAPTERS:
        if not include_channels and adapter.kind == "channel":
            continue
        items.append(adapter.info())
    return items
