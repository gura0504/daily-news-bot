"""Tests for Discord webhook embed formatting, batching, and channel routing."""

from datetime import datetime, timezone

import httpx
import respx

from news_bot.config import NotifierConfig
from news_bot.models import CornerSummary, DigestPayload, DigestStory
from news_bot.notifiers.discord import (
    DiscordWebhookNotifier,
    SAFE_TOTAL_CHARS_PER_MESSAGE,
    _embed_char_count,
    batch_embeds,
    build_corner_embed,
)


def _make_corner(cid: str, story_count: int = 2, webhook_env: str | None = None) -> CornerSummary:
    stories = [
        DigestStory(
            headline=f"Headline {i} for {cid}",
            summary="Concise summary of the event with key details.",
            why_it_matters="Important practical takeaway for readers.",
            source_name="BBC",
            url=f"https://example.com/{cid}/{i}",
            tags=["News", "Highlight"],
        )
        for i in range(1, story_count + 1)
    ]
    return CornerSummary(
        corner_id=cid,
        name=f"Corner {cid}",
        emoji="📰",
        color=0x2563EB,
        tldr=f"Today's TL;DR for {cid}.",
        stories=stories,
        model_used="gemini-helium",
        fetched_count=20,
        discord_webhook_env=webhook_env,
    )


def test_embed_batching_respects_char_limit():
    embeds = [
        build_corner_embed(_make_corner(f"c{i}", story_count=6), "Mon, Dec 28, 2026")
        for i in range(8)
    ]
    batches = batch_embeds(embeds)
    assert len(batches) >= 2
    for batch in batches:
        assert len(batch) <= 10
        assert sum(_embed_char_count(e) for e in batch) <= SAFE_TOTAL_CHARS_PER_MESSAGE


@respx.mock
def test_discord_notifier_routes_per_corner_webhooks(monkeypatch):
    default_url = "https://discord.com/api/webhooks/default/token"
    tech_url = "https://discord.com/api/webhooks/tech/token"
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", default_url)
    monkeypatch.setenv("DISCORD_WEBHOOK_TECH_AI", tech_url)

    route_default = respx.post(default_url).mock(return_value=httpx.Response(204))
    route_tech = respx.post(tech_url).mock(return_value=httpx.Response(204))

    digest = DigestPayload(
        generated_at=datetime(2026, 12, 28, 0, 0, tzinfo=timezone.utc),
        timezone_name="Asia/Hong_Kong",
        corners=[
            _make_corner("global"),
            _make_corner("tech_ai", webhook_env="DISCORD_WEBHOOK_TECH_AI"),
        ],
    )

    notifier = DiscordWebhookNotifier(NotifierConfig(type="discord"))
    with httpx.Client() as client:
        notifier.send(digest, client)

    assert route_default.called
    assert route_tech.called


def test_chinese_corner_embed_uses_localized_labels():
    corner = _make_corner("global", story_count=1)
    corner.language = "Traditional Chinese (繁體中文)"
    embed = build_corner_embed(corner, "Mon, Dec 28, 2026")
    assert embed["description"].startswith("**重點摘要：**")
    assert "*為何重要:*" in embed["fields"][0]["value"]
    assert "閱讀原文（BBC）" in embed["fields"][0]["value"]

