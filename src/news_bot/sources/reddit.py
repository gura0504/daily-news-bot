"""Reddit JSON feed adapter for community discussions across any subreddit."""

from __future__ import annotations

from datetime import datetime, timezone
import logging

import httpx

from news_bot.config import SourceConfig
from news_bot.models import NewsItem
from news_bot.sources.base import BaseSource, clean_text, matches_keywords

logger = logging.getLogger(__name__)


class RedditSource(BaseSource):
    """Fetches top daily posts from a public subreddit JSON endpoint."""

    def fetch(self, source: SourceConfig, client: httpx.Client) -> list[NewsItem]:
        if not source.subreddit:
            raise ValueError(f"Reddit source {source.name!r} is missing 'subreddit'.")

        sub = source.subreddit.strip().removeprefix("r/")
        sort = str(source.params.get("sort", "top"))
        timeframe = str(source.params.get("t", "day"))
        limit = min(max(source.max_items * 2, 15), 50)

        url = f"https://www.reddit.com/r/{sub}/{sort}.json?t={timeframe}&limit={limit}"
        resp = client.get(url)
        resp.raise_for_status()
        payload = resp.json()

        items: list[NewsItem] = []
        for child in payload.get("data", {}).get("children", []):
            post = child.get("data", {})
            if post.get("stickied") or post.get("over_18"):
                continue

            score = int(post.get("score") or 0)
            if score < source.min_score:
                continue

            title = clean_text(post.get("title", ""), max_chars=240)
            permalink = post.get("permalink", "")
            comments_url = f"https://www.reddit.com{permalink}" if permalink else None
            article_url = (post.get("url") or comments_url or "").strip()
            if not title or not article_url:
                continue

            selftext = clean_text(post.get("selftext", ""), max_chars=300)
            summary = selftext or (
                f"r/{sub} discussion ({score} upvotes, {int(post.get('num_comments') or 0)} comments)."
            )
            if not matches_keywords(title, summary, source.keywords):
                continue

            published_at = None
            if post.get("created_utc"):
                published_at = datetime.fromtimestamp(float(post["created_utc"]), tz=timezone.utc)

            items.append(
                NewsItem(
                    title=title,
                    url=article_url,
                    source_name=source.name,
                    summary=summary,
                    published_at=published_at,
                    score=score,
                    comments_url=comments_url,
                )
            )
            if len(items) >= source.max_items:
                break

        logger.info("Reddit [%s]: fetched %d item(s)", source.name, len(items))
        return items
