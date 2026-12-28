"""Abstract base class for delivery channel notifiers (Discord, Telegram, Slack, Email, etc.)."""

from __future__ import annotations

from abc import ABC, abstractmethod

import httpx

from news_bot.models import DigestPayload


class BaseNotifier(ABC):
    """Abstract base class for digest delivery adapters."""

    @abstractmethod
    def send(self, digest: DigestPayload, client: httpx.Client) -> None:
        """Deliver the formatted daily digest."""
