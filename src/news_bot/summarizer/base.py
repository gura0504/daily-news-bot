"""Abstract interface for LLM summarizer backends."""

from __future__ import annotations

from abc import ABC, abstractmethod

from news_bot.config import CornerConfig
from news_bot.models import CornerSummary, NewsItem


class BaseSummarizer(ABC):
    """Abstract base class for daily corner summarizers."""

    @abstractmethod
    def summarize_corner(
        self,
        corner: CornerConfig,
        items: list[NewsItem],
        language: str = "English",
    ) -> CornerSummary:
        """Synthesize raw news items into a structured CornerSummary."""
