"""Hacker News Firebase API adapter for high-signal tech, AI, and engineering discussions."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import logging

import httpx

from news_bot.config import SourceConfig
from news_bot.models import NewsItem
from news_bot.sources.base import BaseSource, clean_text, matches_keywords

logger = logging.getLogger(__name__)

HN_BASE = "https://hacker-news.firebaseio.com/v0"


class HackerNewsSource(BaseSource):
    """Fetches top or best stories from Hacker News filtered by score and optional keywords."""

    def fetch(self, source: SourceConfig, client: httpx.Client) -> list[NewsItem]:
        feed_kind = str(source.params.get("feed", "top")).lower()
        endpoint = "beststories" if feed_kind == "best" else "topstories"
        scan_limit = int(source.params.get("scan_limit", max(source.max_items * 4, 40)))

        resp = client.get(f"{HN_BASE}/{endpoint}.json")
        resp.raise_for_status()
        story_ids = resp.json()[:scan_limit]

        def _fetch_one(sid: int) -> dict | None:
            try:
                r = client.get(f"{HN_BASE}/item/{sid}.json")
                r.raise_for_status()
                return r.json()
            except Exception:
                return None

        raw_stories: list[dict] = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(_fetch_one, sid) for sid in story_ids]
            for fut in as_completed(futures):
                data = fut.result()
                if data and data.get("type") == "story" and not data.get("dead") and not data.get("deleted"):
                    raw_stories.append(data)

        # Preserve high-score ordering
        raw_stories.sort(key=lambda s: int(s.get("score") or 0), reverse=True)

        items: list[NewsItem] = []
        for story in raw_stories:
            score = int(story.get("score") or 0)
            if score < source.min_score:
                continue

            title = clean_text(story.get("title", ""), max_chars=240)
            sid = story.get("id")
            comments_url = f"https://news.ycombinator.com/item?id={sid}"
            url = (story.get("url") or comments_url).strip()
            summary = clean_text(story.get("text", ""), max_chars=300)
            if not summary:
                descendants = int(story.get("descendants") or 0)
                summary = f"Hacker News discussion ({score} points, {descendants} comments)."

            if not matches_keywords(title, summary, source.keywords):
                continue

            published_at = None
            if story.get("time"):
                published_at = datetime.fromtimestamp(int(story["time"]), tz=timezone.utc)

            items.append(
                NewsItem(
                    title=title,
                    url=url,
                    source_name=source.name,
                    summary=summary,
                    published_at=published_at,
                    score=score,
                    comments_url=comments_url,
                )
            )
            if len(items) >= source.max_items:
                break

        logger.info("HackerNews [%s]: fetched %d item(s)", source.name, len(items))
        return items
