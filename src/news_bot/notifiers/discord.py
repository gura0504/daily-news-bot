"""Discord Webhook notifier with rich embeds, limit-safe batching, and per-corner channel routing."""

from __future__ import annotations

from collections import defaultdict
import logging
import os
import time
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from news_bot.config import NotifierConfig
from news_bot.models import CornerSummary, DigestPayload
from news_bot.notifiers.base import BaseNotifier

logger = logging.getLogger(__name__)

MAX_TITLE = 256
MAX_DESCRIPTION = 4096
MAX_FIELD_NAME = 256
MAX_FIELD_VALUE = 1024
MAX_EMBEDS_PER_MESSAGE = 10
SAFE_TOTAL_CHARS_PER_MESSAGE = 5500  # Discord hard limit is 6000


def _truncate(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _embed_char_count(embed: dict[str, Any]) -> int:
    total = len(embed.get("title", "")) + len(embed.get("description", ""))
    footer = embed.get("footer")
    if isinstance(footer, dict):
        total += len(footer.get("text", ""))
    author = embed.get("author")
    if isinstance(author, dict):
        total += len(author.get("name", ""))
    for field in embed.get("fields", []):
        total += len(field.get("name", "")) + len(field.get("value", ""))
    return total


def _is_chinese(language: str) -> bool:
    lowered = (language or "").lower()
    return any(token in lowered for token in ("chinese", "zh", "中文", "繁體", "简体", "粵語"))


def build_corner_embed(corner: CornerSummary, date_label: str) -> dict[str, Any]:
    """Convert a CornerSummary into a Discord embed object within API limits."""
    zh = _is_chinese(corner.language)
    tldr_label = "重點摘要" if zh else "TL;DR"
    why_label = "為何重要" if zh else "Why it matters"
    empty_msg = "_今日暫無符合條件的新聞。_" if zh else "_No qualifying new stories today._"

    fields: list[dict[str, Any]] = []
    for idx, story in enumerate(corner.stories[:25], start=1):
        tag_prefix = f"[{' · '.join(story.tags)}] " if story.tags else ""
        name = _truncate(f"{idx}. {story.headline}", MAX_FIELD_NAME)

        parts = [story.summary]
        if story.why_it_matters:
            parts.append(f"*{why_label}:* {story.why_it_matters}")
        read_link = (
            f"[閱讀原文（{story.source_name}）]({story.url})"
            if zh
            else f"[Read on {story.source_name}]({story.url})"
        )
        parts.append(f"{tag_prefix}{read_link}")
        value = _truncate("\n".join(parts), MAX_FIELD_VALUE)

        fields.append({"name": name, "value": value, "inline": False})

    description = _truncate(f"**{tldr_label}：** {corner.tldr}" if zh else f"**{tldr_label}:** {corner.tldr}", MAX_DESCRIPTION)
    if not fields:
        description = _truncate(f"{description}\n\n{empty_msg}", MAX_DESCRIPTION)

    footer_bits = [date_label]
    if corner.fetched_count:
        footer_bits.append(
            f"精選 {len(corner.stories)} 則（共 {corner.fetched_count} 則候選）"
            if zh
            else f"{len(corner.stories)} picks from {corner.fetched_count} candidates"
        )
    if corner.model_used and corner.model_used != "none":
        footer_bits.append(f"via {corner.model_used}")

    return {
        "title": _truncate(f"{corner.emoji} {corner.name}", MAX_TITLE),
        "description": description,
        "color": corner.color,
        "fields": fields,
        "footer": {"text": " · ".join(footer_bits)},
    }


def batch_embeds(embeds: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group embeds into webhook-safe batches (<= 10 embeds and <= 5500 chars each)."""
    batches: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_chars = 0

    for embed in embeds:
        size = _embed_char_count(embed)
        if current and (
            len(current) >= MAX_EMBEDS_PER_MESSAGE
            or current_chars + size > SAFE_TOTAL_CHARS_PER_MESSAGE
        ):
            batches.append(current)
            current = []
            current_chars = 0
        current.append(embed)
        current_chars += size

    if current:
        batches.append(current)
    return batches


class DiscordWebhookNotifier(BaseNotifier):
    """Posts formatted rich embeds to one or more Discord webhooks."""

    def __init__(self, config: NotifierConfig, default_webhook_url: str | None = None) -> None:
        self.config = config
        self._default_webhook_url = default_webhook_url

    def _resolve_webhook_url(self, env_name: str | None) -> str:
        if env_name:
            override = os.environ.get(env_name, "").strip()
            if override:
                return override
        if self._default_webhook_url:
            return self._default_webhook_url
        default_url = os.environ.get(self.config.webhook_env, "").strip()
        if not default_url:
            raise RuntimeError(
                f"Discord webhook URL not found in environment variable {self.config.webhook_env!r}."
            )
        return default_url

    def _post_payload(self, webhook_url: str, payload: dict[str, Any], client: httpx.Client) -> None:
        for attempt in range(3):
            resp = client.post(webhook_url, json=payload)
            if resp.status_code == 429:
                retry_after = float(resp.headers.get("Retry-After", "2.0"))
                logger.warning("Discord rate limited; retrying after %.1fs", retry_after)
                time.sleep(min(retry_after, 10.0))
                continue
            if 200 <= resp.status_code < 300:
                return
            raise RuntimeError(
                f"Discord webhook returned HTTP {resp.status_code}: {resp.text[:300]}"
            )
        raise RuntimeError("Discord webhook failed after repeated rate-limit retries.")

    def send(self, digest: DigestPayload, client: httpx.Client) -> None:
        if not digest.corners:
            logger.info("No corners in digest; skipping Discord delivery.")
            return

        tz = ZoneInfo(digest.timezone_name)
        local_dt = digest.generated_at.astimezone(tz)
        date_label = local_dt.strftime("%a, %b %d, %Y")
        web_url = (digest.web_url or os.environ.get("WEB_READER_URL", "")).strip()
        header_line = f"🗞️ **Daily News Briefing — {date_label}** ({digest.timezone_name})"
        if web_url:
            header_line += f"\n📖 [Open Web Reader Edition](<{web_url}>)"

        # Group corners by target webhook URL so optional per-corner channels work seamlessly
        grouped: dict[str, list[CornerSummary]] = defaultdict(list)
        for corner in digest.corners:
            url = self._resolve_webhook_url(corner.discord_webhook_env)
            grouped[url].append(corner)

        for webhook_url, corners in grouped.items():
            embeds = [build_corner_embed(c, date_label) for c in corners]
            batches = batch_embeds(embeds)
            for idx, batch in enumerate(batches):
                payload: dict[str, Any] = {
                    "username": self.config.username,
                    "embeds": batch,
                }
                if self.config.avatar_url:
                    payload["avatar_url"] = self.config.avatar_url
                if idx == 0:
                    payload["content"] = header_line

                self._post_payload(webhook_url, payload, client)
                if idx < len(batches) - 1:
                    time.sleep(0.6)

            logger.info(
                "Delivered %d corner(s) in %d Discord message(s).",
                len(corners),
                len(batches),
            )
