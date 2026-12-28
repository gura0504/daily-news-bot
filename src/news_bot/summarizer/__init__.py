"""Summarizer provider registry."""

from __future__ import annotations

from news_bot.config import SummarizerConfig
from news_bot.summarizer.base import BaseSummarizer
from news_bot.summarizer.gemini import GeminiSummarizer, build_extractive_summary


def create_summarizer(config: SummarizerConfig) -> BaseSummarizer:
    provider = config.provider.lower()
    if provider == "gemini":
        return GeminiSummarizer(config)
    raise ValueError(f"Unsupported summarizer provider: {config.provider!r}")


__all__ = [
    "BaseSummarizer",
    "GeminiSummarizer",
    "build_extractive_summary",
    "create_summarizer",
]
