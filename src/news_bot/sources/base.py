"""Base interface and shared HTTP helpers for pluggable news source adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from html import unescape
import re

import httpx

from news_bot.config import SourceConfig
from news_bot.models import NewsItem

DEFAULT_USER_AGENT = "daily-news-bot/0.1 (+https://github.com/gura0504/daily-news-bot)"
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


def clean_text(raw: str | None, max_chars: int = 400) -> str:
    """Strip HTML tags, unescape entities, collapse whitespace, and truncate."""
    if not raw:
        return ""
    text = _HTML_TAG_RE.sub(" ", raw)
    text = unescape(text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    if len(text) > max_chars:
        text = text[: max_chars - 1].rstrip() + "…"
    return text


def build_http_client(timeout: float = 15.0) -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(timeout, connect=10.0),
        follow_redirects=True,
        headers={"User-Agent": DEFAULT_USER_AGENT},
    )


def matches_keywords(title: str, summary: str, keywords: list[str]) -> bool:
    """Return True if no keywords are set, or at least one keyword appears in title/summary."""
    if not keywords:
        return True
    haystack = f"{title} {summary}".lower()
    return any(kw.lower() in haystack for kw in keywords)


class BaseSource(ABC):
    """Abstract base class for all news source adapters."""

    @abstractmethod
    def fetch(self, source: SourceConfig, client: httpx.Client) -> list[NewsItem]:
        """Fetch raw items from the configured source."""
