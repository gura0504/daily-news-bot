"""Google News RSS query adapter — ideal for adding any new topic, ticker, artist, or city."""

from __future__ import annotations

from urllib.parse import quote_plus

import httpx

from news_bot.config import SourceConfig
from news_bot.models import NewsItem
from news_bot.sources.base import BaseSource
from news_bot.sources.rss import RSSSource


class GoogleNewsSource(BaseSource):
    """Fetches topic/keyword headlines from Google News RSS search."""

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
        return self._rss.fetch(delegated, client)
