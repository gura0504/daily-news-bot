"""Notifier registry for pluggable delivery channels."""

from __future__ import annotations

from news_bot.config import NotifierConfig
from news_bot.notifiers.base import BaseNotifier
from news_bot.notifiers.discord import DiscordWebhookNotifier


def create_notifier(config: NotifierConfig) -> BaseNotifier:
    channel = config.type.lower()
    if channel == "discord":
        return DiscordWebhookNotifier(config)
    raise ValueError(f"Unsupported notifier type: {config.type!r}")


__all__ = [
    "BaseNotifier",
    "DiscordWebhookNotifier",
    "create_notifier",
]
