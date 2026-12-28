"""Generic RSS / Atom feed source adapter."""

from __future__ import annotations

from calendar import timegm
from datetime import datetime, timezone
import logging

import feedparser
import httpx

from news_bot.config import SourceConfig
from news_bot.models import NewsItem
from news_bot.sources.base import BaseSource, clean_text, matches_keywords

logger = logging.getLogger(__name__)


def _parse_entry_time(entry: dict) -> datetime | None:
    for attr in ("published_parsed", "updated_parsed"):
        parsed = entry.get(attr)
        if parsed:
            try:
                return datetime.fromtimestamp(timegm(parsed), tz=timezone.utc)
            except (TypeError, ValueError, OverflowError):
                continue
    return None


class RSSSource(BaseSource):
    """Fetches items from any standard RSS or Atom feed URL."""

    def fetch(self, source: SourceConfig, client: httpx.Client) -> list[NewsItem]:
        if not source.url:
            raise ValueError(f"RSS source {source.name!r} is missing 'url'.")

        response = client.get(source.url)
        response.raise_for_status()
        feed = feedparser.parse(response.text)

        items: list[NewsItem] = []
        for entry in feed.entries:
            title = clean_text(entry.get("title", ""), max_chars=240)
            link = (entry.get("link") or "").strip()
            if not title or not link:
                continue

            raw_summary = entry.get("summary") or entry.get("description") or ""
            summary = clean_text(raw_summary, max_chars=400)
            if not matches_keywords(title, summary, source.keywords):
                continue

            tags = [
                clean_text(t.get("term", ""), max_chars=40)
                for t in entry.get("tags", [])
                if isinstance(t, dict) and t.get("term")
            ][:5]

            items.append(
                NewsItem(
                    title=title,
                    url=link,
                    source_name=source.name,
                    summary=summary,
                    published_at=_parse_entry_time(entry),
                    tags=tags,
                )
            )
            if len(items) >= source.max_items:
                break

        logger.info("RSS [%s]: fetched %d item(s)", source.name, len(items))
        return items
