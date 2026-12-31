"""Core data models for news items, corner summaries, and daily digests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib


@dataclass
class NewsItem:
    """Normalized article or discussion item fetched from any source adapter."""

    title: str
    url: str
    source_name: str
    summary: str = ""
    published_at: datetime | None = None
    score: int | None = None
    comments_url: str | None = None
    priority: bool = False
    outlets_covering: int = 1
    duplicate_urls: list[str] = field(default_factory=list)
    duplicate_titles: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)

    @property
    def item_id(self) -> str:
        """Stable deduplication identifier based on normalized URL."""
        normalized = self.url.strip().rstrip("/").lower()
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]

    def age_hours(self, now: datetime | None = None) -> float | None:
        if self.published_at is None:
            return None
        ref = now or datetime.now(timezone.utc)
        published = self.published_at
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        return max(0.0, (ref - published).total_seconds() / 3600.0)


@dataclass
class DigestStory:
    """Single synthesized story inside a corner summary."""

    headline: str
    summary: str
    why_it_matters: str
    source_name: str
    url: str
    tags: list[str] = field(default_factory=list)
    related_urls: list[str] = field(default_factory=list)
    related_titles: list[str] = field(default_factory=list)


@dataclass
class CornerSummary:
    """Summarized daily briefing for a single topic corner."""

    corner_id: str
    name: str
    emoji: str
    color: int
    tldr: str
    stories: list[DigestStory] = field(default_factory=list)
    model_used: str = ""
    fetched_count: int = 0
    discord_webhook_env: str | None = None
    language: str = "English"


@dataclass
class DigestPayload:
    """Complete daily digest ready for delivery across one or more notifiers."""

    generated_at: datetime
    timezone_name: str
    corners: list[CornerSummary] = field(default_factory=list)
    web_url: str | None = None
