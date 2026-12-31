"""Source adapter registry and corner-level fetching orchestration."""

from __future__ import annotations

from datetime import datetime, timezone
import logging

import httpx

from news_bot.config import CornerConfig, SourceConfig
from news_bot.dedup import cluster_candidates
from news_bot.models import NewsItem
from news_bot.sources.base import BaseSource
from news_bot.sources.google_news import GoogleNewsSource
from news_bot.sources.hackernews import HackerNewsSource
from news_bot.sources.reddit import RedditSource
from news_bot.sources.rss import RSSSource

logger = logging.getLogger(__name__)

SOURCE_REGISTRY: dict[str, type[BaseSource]] = {
    "rss": RSSSource,
    "hackernews": HackerNewsSource,
    "google_news": GoogleNewsSource,
    "reddit": RedditSource,
}


def get_source_adapter(source_type: str) -> BaseSource:
    adapter_cls = SOURCE_REGISTRY.get(source_type.lower())
    if adapter_cls is None:
        supported = ", ".join(sorted(SOURCE_REGISTRY))
        raise ValueError(
            f"Unsupported source type {source_type!r}. Supported types: {supported}"
        )
    return adapter_cls()


def fetch_source(source: SourceConfig, client: httpx.Client) -> list[NewsItem]:
    adapter = get_source_adapter(source.type)
    return adapter.fetch(source, client)


def fetch_corner_items(
    corner: CornerConfig,
    client: httpx.Client,
    now: datetime | None = None,
) -> list[NewsItem]:
    """Fetch, filter by recency, cluster same-day duplicates, and rank candidates."""
    ref = now or datetime.now(timezone.utc)
    collected: list[NewsItem] = []
    seen_ids: set[str] = set()

    for source in corner.sources:
        try:
            items = fetch_source(source, client)
        except Exception as exc:
            logger.warning(
                "Source [%s] in corner [%s] failed: %s",
                source.name,
                corner.id,
                exc,
            )
            continue

        for item in items:
            age = item.age_hours(ref)
            if age is not None and age > corner.lookback_hours:
                continue
            if item.item_id in seen_ids:
                continue
            if source.priority:
                item.priority = True
            seen_ids.add(item.item_id)
            collected.append(item)

    clustered = cluster_candidates(collected)
    if len(clustered) < len(collected):
        logger.info(
            "Corner [%s]: clustered %d raw item(s) into %d distinct candidate(s)",
            corner.id,
            len(collected),
            len(clustered),
        )

    # Sort priority watchlist items first, then multi-outlet buzz, then newest/highest-score
    clustered.sort(
        key=lambda i: (
            i.priority,
            min(i.outlets_covering, 5),
            i.published_at is not None,
            i.published_at or datetime.min.replace(tzinfo=timezone.utc),
            i.score or 0,
        ),
        reverse=True,
    )
    return clustered
