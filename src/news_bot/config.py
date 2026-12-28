"""Configuration loader and schema validation for corners.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class SourceConfig:
    """Configuration for a single news source inside a corner."""

    type: str
    name: str
    url: str | None = None
    query: str | None = None
    subreddit: str | None = None
    max_items: int = 12
    min_score: int = 0
    priority: bool = False
    keywords: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class CornerConfig:
    """Configuration for a topic corner (e.g., Global News, Tech & AI, Stocks)."""

    id: str
    name: str
    emoji: str = "📰"
    color: int = 0x2563EB
    enabled: bool = True
    max_items: int = 5
    lookback_hours: int = 36
    focus_instructions: str = ""
    language: str | None = None
    discord_webhook_env: str | None = None
    sources: list[SourceConfig] = field(default_factory=list)


@dataclass
class SummarizerConfig:
    """LLM summarization settings."""

    provider: str = "gemini"
    models: list[str] = field(
        default_factory=lambda: [
            "gemini-helium",
            "gemini-3.8-flash",
            "gemini-3.5-flash-lite",
        ]
    )
    temperature: float = 0.2
    request_delay_seconds: float = 2.0


@dataclass
class NotifierConfig:
    """Delivery channel configuration."""

    type: str = "discord"
    enabled: bool = True
    webhook_env: str = "DISCORD_WEBHOOK_URL"
    username: str = "Daily News Bot"
    avatar_url: str | None = None


@dataclass
class BotConfig:
    """Top-level bot configuration."""

    timezone: str = "Asia/Hong_Kong"
    language: str = "English"
    dedup_retention_days: int = 7
    summarizer: SummarizerConfig = field(default_factory=SummarizerConfig)
    notifiers: list[NotifierConfig] = field(default_factory=list)
    corners: list[CornerConfig] = field(default_factory=list)

    def get_enabled_corners(self, only_ids: list[str] | None = None) -> list[CornerConfig]:
        if only_ids:
            wanted = {cid.strip() for cid in only_ids if cid.strip()}
            selected = [c for c in self.corners if c.id in wanted]
            missing = wanted - {c.id for c in selected}
            if missing:
                available = ", ".join(c.id for c in self.corners)
                raise ValueError(
                    f"Unknown corner id(s): {', '.join(sorted(missing))}. "
                    f"Available: {available}"
                )
            return selected
        return [c for c in self.corners if c.enabled]


def _parse_color(raw: Any, default: int = 0x2563EB) -> int:
    if raw is None:
        return default
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        cleaned = raw.strip().lstrip("#").removeprefix("0x").removeprefix("0X")
        return int(cleaned, 16)
    raise ValueError(f"Unsupported color format: {raw!r}")


def load_config(path: str | Path) -> BotConfig:
    """Load and validate a YAML bot configuration file."""
    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")

    with config_path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}

    bot_raw = raw.get("bot", {})
    sum_raw = raw.get("summarizer", {})
    summarizer = SummarizerConfig(
        provider=str(sum_raw.get("provider", "gemini")),
        models=list(
            sum_raw.get(
                "models",
                ["gemini-helium", "gemini-3.8-flash", "gemini-3.5-flash-lite"],
            )
        ),
        temperature=float(sum_raw.get("temperature", 0.2)),
        request_delay_seconds=float(sum_raw.get("request_delay_seconds", 2.0)),
    )

    notifiers_raw = raw.get("notifiers", [{"type": "discord", "enabled": True}])
    notifiers = [
        NotifierConfig(
            type=str(n.get("type", "discord")),
            enabled=bool(n.get("enabled", True)),
            webhook_env=str(n.get("webhook_env", "DISCORD_WEBHOOK_URL")),
            username=str(n.get("username", "Daily News Bot")),
            avatar_url=n.get("avatar_url"),
        )
        for n in notifiers_raw
    ]

    corners: list[CornerConfig] = []
    seen_ids: set[str] = set()
    for c in raw.get("corners", []):
        cid = str(c["id"]).strip()
        if not cid:
            raise ValueError("Every corner must have a non-empty 'id'.")
        if cid in seen_ids:
            raise ValueError(f"Duplicate corner id: {cid!r}")
        seen_ids.add(cid)

        sources = [
            SourceConfig(
                type=str(s["type"]).strip().lower(),
                name=str(s["name"]).strip(),
                url=s.get("url"),
                query=s.get("query"),
                subreddit=s.get("subreddit"),
                max_items=int(s.get("max_items", 12)),
                min_score=int(s.get("min_score", 0)),
                priority=bool(s.get("priority", False)),
                keywords=[str(k) for k in s.get("keywords", [])],
                params=dict(s.get("params", {})),
            )
            for s in c.get("sources", [])
        ]

        corners.append(
            CornerConfig(
                id=cid,
                name=str(c["name"]).strip(),
                emoji=str(c.get("emoji", "📰")),
                color=_parse_color(c.get("color")),
                enabled=bool(c.get("enabled", True)),
                max_items=int(c.get("max_items", 5)),
                lookback_hours=int(c.get("lookback_hours", 36)),
                focus_instructions=str(c.get("focus_instructions", "")).strip(),
                language=(str(c["language"]).strip() if c.get("language") else None),
                discord_webhook_env=c.get("discord_webhook_env"),
                sources=sources,
            )
        )

    return BotConfig(
        timezone=str(bot_raw.get("timezone", "Asia/Hong_Kong")),
        language=str(bot_raw.get("language", "English")),
        dedup_retention_days=int(bot_raw.get("dedup_retention_days", 7)),
        summarizer=summarizer,
        notifiers=notifiers,
        corners=corners,
    )
