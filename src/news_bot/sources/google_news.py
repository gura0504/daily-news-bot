"""Google News RSS query adapter — ideal for adding any new topic, ticker, artist, or city."""

from __future__ import annotations

import logging
import time
from urllib.parse import quote_plus

import httpx

from news_bot.config import SourceConfig
from news_bot.models import NewsItem
from news_bot.sources.base import BaseSource
from news_bot.sources.rss import RSSSource

logger = logging.getLogger(__name__)


class GoogleNewsSource(BaseSource):
    """Fetches topic/keyword headlines from Google News RSS search."""

    _last_request_ts: float = 0.0

    def __init__(self) -> None:
        self._rss = RSSSource()

    def fetch(self, source: SourceConfig, client: httpx.Client) -> list[NewsItem]:
        if not source.query:
            raise ValueError(f"Google News source {source.name!r} is missing 'query'.")

        hl = str(source.params.get("hl", "en-US"))
        gl = str(source.params.get("gl", "US"))
        ceid = str(source.params.get("ceid", f"{gl}:en"))
        when = str(source.params.get("when", "1d"))

        query_expr = source.query.strip()
        if when and "when:" not in query_expr:
            query_expr = f"{query_expr} when:{when}"

        encoded = quote_plus(query_expr)
        rss_url = (
            f"https://news.google.com/rss/search?q={encoded}"
            f"&hl={hl}&gl={gl}&ceid={ceid}"
        )

        delegated = SourceConfig(
            type="rss",
            name=source.name,
            url=rss_url,
            max_items=source.max_items,
            keywords=source.keywords,
        )

        # Gentle pacing across multiple Google News RSS queries to avoid 429 responses
        elapsed = time.monotonic() - GoogleNewsSource._last_request_ts
        if elapsed < 1.2:
            time.sleep(1.2 - elapsed)

        for attempt in range(2):
            GoogleNewsSource._last_request_ts = time.monotonic()
            try:
                return self._rss.fetch(delegated, client)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 429 and attempt == 0:
                    logger.warning("Google News [%s] returned 429; retrying after 4s", source.name)
                    time.sleep(4.0)
                    continue
                raise
        return []
