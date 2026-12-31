"""Tests for RSS, Hacker News, Google News, and Reddit source adapters."""

import httpx
import respx

from news_bot.config import SourceConfig
from news_bot.sources import fetch_source

SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Test Feed</title>
    <item>
      <title>New AI Coding Agent Released</title>
      <link>https://example.com/ai-agent</link>
      <description>&lt;p&gt;Major software engineering breakthrough.&lt;/p&gt;</description>
      <pubDate>Mon, 28 Dec 2026 06:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Unrelated Sports Recap</title>
      <link>https://example.com/sports</link>
      <description>Team won the match.</description>
      <pubDate>Mon, 28 Dec 2026 05:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""


@respx.mock
def test_rss_source_with_keyword_filter():
    respx.get("https://feeds.example.com/tech.xml").mock(
        return_value=httpx.Response(200, text=SAMPLE_RSS)
    )
    src = SourceConfig(
        type="rss",
        name="Example Tech",
        url="https://feeds.example.com/tech.xml",
        keywords=["AI", "coding"],
        max_items=5,
    )
    with httpx.Client() as client:
        items = fetch_source(src, client)

    assert len(items) == 1
    assert items[0].title == "New AI Coding Agent Released"
    assert items[0].summary == "Major software engineering breakthrough."
    assert items[0].published_at is not None


@respx.mock
def test_hackernews_source_filters_by_score():
    respx.get("https://hacker-news.firebaseio.com/v0/topstories.json").mock(
        return_value=httpx.Response(200, json=[101, 102])
    )
    respx.get("https://hacker-news.firebaseio.com/v0/item/101.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": 101,
                "type": "story",
                "title": "Rust Compiler Speedup 2x",
                "url": "https://blog.rust-lang.org/speedup",
                "score": 250,
                "descendants": 90,
                "time": 1798430400,
            },
        )
    )
    respx.get("https://hacker-news.firebaseio.com/v0/item/102.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": 102,
                "type": "story",
                "title": "Low Score Post",
                "url": "https://example.com/low",
                "score": 15,
                "descendants": 2,
                "time": 1798430400,
            },
        )
    )

    src = SourceConfig(type="hackernews", name="HN", min_score=100, max_items=5)
    with httpx.Client() as client:
        items = fetch_source(src, client)

    assert len(items) == 1
    assert items[0].title == "Rust Compiler Speedup 2x"
    assert items[0].score == 250


@respx.mock
def test_google_news_source_builds_query_url():
    route = respx.get(url__startswith="https://news.google.com/rss/search").mock(
        return_value=httpx.Response(200, text=SAMPLE_RSS)
    )
    src = SourceConfig(type="google_news", name="HK Concerts", query="concert Hong Kong", max_items=5)
    with httpx.Client() as client:
        items = fetch_source(src, client)

    assert route.called
    assert "when%3A1d" in str(route.calls[0].request.url)
    assert len(items) == 2


@respx.mock
def test_priority_sources_sort_first():
    from news_bot.config import CornerConfig
    from news_bot.sources import fetch_corner_items

    respx.get("https://feeds.example.com/general.xml").mock(
        return_value=httpx.Response(200, text=SAMPLE_RSS)
    )
    priority_rss = SAMPLE_RSS.replace(
        "New AI Coding Agent Released", "OddRe: Releases First Album"
    ).replace(
        "https://example.com/ai-agent", "https://example.com/oddre"
    ).replace(
        "Mon, 28 Dec 2026 06:00:00 GMT", "Sun, 27 Dec 2026 06:00:00 GMT"
    )
    respx.get("https://feeds.example.com/watchlist.xml").mock(
        return_value=httpx.Response(200, text=priority_rss)
    )

    corner = CornerConfig(
        id="music",
        name="Japan Music",
        lookback_hours=72,
        sources=[
            SourceConfig(type="rss", name="General", url="https://feeds.example.com/general.xml", max_items=2),
            SourceConfig(
                type="rss",
                name="Watchlist",
                url="https://feeds.example.com/watchlist.xml",
                priority=True,
                keywords=["OddRe:"],
                max_items=2,
            ),
        ],
    )
    from datetime import datetime, timezone

    with httpx.Client() as client:
        items = fetch_corner_items(
            corner,
            client,
            now=datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc),
        )

    assert items[0].title == "OddRe: Releases First Album"
    assert items[0].priority is True

