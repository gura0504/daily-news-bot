"""Main CLI entrypoint for the Daily News Bot pipeline."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import logging
import os
import sys
import time

from dotenv import load_dotenv

from news_bot.config import BotConfig, load_config
from news_bot.models import CornerSummary, DigestPayload
from news_bot.notifiers import create_notifier
from news_bot.sources import fetch_corner_items
from news_bot.sources.base import build_http_client
from news_bot.state import StateStore
from news_bot.summarizer import build_extractive_summary, create_summarizer
from news_bot.web_publisher import load_recent_covered_stories, publish_web_edition

logger = logging.getLogger("news_bot")


def format_console_preview(digest: DigestPayload) -> str:
    """Render a readable terminal preview of the digest (used for --dry-run)."""
    lines = [
        "=" * 72,
        f"DAILY NEWS BRIEFING ({digest.generated_at.strftime('%Y-%m-%d %H:%M UTC')} | {digest.timezone_name})",
        "=" * 72,
    ]
    for corner in digest.corners:
        lines.append(f"\n{corner.emoji} {corner.name}  [model: {corner.model_used} | candidates: {corner.fetched_count}]")
        lines.append(f"TL;DR: {corner.tldr}")
        lines.append("-" * 72)
        if not corner.stories:
            lines.append("  (No qualifying new stories)")
            continue
        for idx, story in enumerate(corner.stories, start=1):
            tags = f" [{' · '.join(story.tags)}]" if story.tags else ""
            lines.append(f"  {idx}. {story.headline}{tags}")
            lines.append(f"     {story.summary}")
            if story.why_it_matters:
                lines.append(f"     Why it matters: {story.why_it_matters}")
            lines.append(f"     Source: {story.source_name} -> {story.url}")
    lines.append("\n" + "=" * 72)
    return "\n".join(lines)


def run_pipeline(
    config: BotConfig,
    *,
    only_corners: list[str] | None = None,
    state_path: str = "state/seen_items.json",
    web_dir: str | None = None,
    web_url: str | None = None,
    dry_run: bool = False,
    no_llm: bool = False,
    skip_state: bool = False,
) -> DigestPayload:
    """Execute the full fetch -> dedup -> summarize -> publish -> deliver pipeline."""
    corners = config.get_enabled_corners(only_corners)
    if not corners:
        raise ValueError("No enabled corners found in configuration.")

    state = StateStore(state_path, retention_days=config.dedup_retention_days)
    state.prune()

    use_llm = not no_llm
    if use_llm and dry_run and not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
        logger.warning(
            "GEMINI_API_KEY is not set during --dry-run; falling back to extractive preview."
        )
        use_llm = False

    summarizer = create_summarizer(config.summarizer) if use_llm else None
    summaries: list[CornerSummary] = []
    delivered_records: list[tuple[str, list[str], list[str]]] = []

    with build_http_client() as client:
        for idx, corner in enumerate(corners):
            logger.info("=== Processing corner: %s (%s) ===", corner.name, corner.id)
            raw_items = fetch_corner_items(corner, client)

            recent_stories = (
                []
                if (skip_state or not web_dir)
                else load_recent_covered_stories(
                    web_dir,
                    corner.id,
                    lookback_days=max(1, min(config.dedup_retention_days, 7)),
                )
            )
            archive_titles = [r["headline"] for r in recent_stories if r.get("headline")]
            archive_urls = {r["url"].strip().rstrip("/").lower() for r in recent_stories if r.get("url")}

            if skip_state:
                fresh_items = raw_items
            else:
                fresh_items = state.filter_unseen(
                    [
                        item
                        for item in raw_items
                        if item.url.strip().rstrip("/").lower() not in archive_urls
                    ],
                    corner_id=corner.id,
                    extra_seen_titles=archive_titles,
                )

            logger.info(
                "Corner [%s]: %d distinct candidate(s) -> %d unseen (editorial memory: %d recent)",
                corner.id,
                len(raw_items),
                len(fresh_items),
                len(recent_stories),
            )

            corner_language = corner.language or config.language
            if summarizer is not None:
                summary = summarizer.summarize_corner(
                    corner,
                    fresh_items,
                    language=corner_language,
                    recent_stories=recent_stories,
                )
            else:
                summary = build_extractive_summary(
                    corner, fresh_items, language=corner_language
                )

            summaries.append(summary)
            corner_urls: list[str] = []
            corner_titles: list[str] = []
            for story in summary.stories:
                corner_urls.append(story.url)
                corner_urls.extend(story.related_urls)
                corner_titles.append(story.headline)
                corner_titles.extend(story.related_titles)
            delivered_records.append((corner.id, corner_urls, corner_titles))

            if summarizer is not None and idx < len(corners) - 1 and config.summarizer.request_delay_seconds > 0:
                time.sleep(config.summarizer.request_delay_seconds)

        resolved_web_url = (web_url or os.environ.get("WEB_READER_URL", "")).strip() or None
        digest = DigestPayload(
            generated_at=datetime.now(timezone.utc),
            timezone_name=config.timezone,
            corners=summaries,
            web_url=resolved_web_url,
        )

        if web_dir:
            publish_web_edition(digest, web_dir)

        if dry_run:
            print(format_console_preview(digest))
        else:
            enabled_notifiers = [n for n in config.notifiers if n.enabled]
            if not enabled_notifiers:
                raise ValueError("No enabled notifiers configured.")
            for notifier_cfg in enabled_notifiers:
                notifier = create_notifier(notifier_cfg)
                notifier.send(digest, client)

    if not dry_run and not skip_state and delivered_records:
        total_urls = 0
        total_titles = 0
        for corner_id, urls, titles in delivered_records:
            if urls or titles:
                state.mark_delivered(urls=urls, titles=titles, corner_id=corner_id)
                total_urls += len(urls)
                total_titles += len(titles)
        state.save()
        logger.info(
            "Saved %d delivered/related URL(s) and %d title(s) to %s",
            total_urls,
            total_titles,
            state_path,
        )

    return digest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Daily News Bot — fetch, summarize with Gemini, publish web edition, and send to Discord."
    )
    parser.add_argument(
        "--config",
        default="config/corners.yaml",
        help="Path to corners YAML configuration file (default: config/corners.yaml).",
    )
    parser.add_argument(
        "--state-file",
        default="state/seen_items.json",
        help="Path to deduplication state file (default: state/seen_items.json).",
    )
    parser.add_argument(
        "--web-dir",
        default="",
        help="Optional path to static web reader directory (e.g. site) to write JSON archive editions.",
    )
    parser.add_argument(
        "--web-url",
        default="",
        help="Optional public URL of the web reader to include in Discord notifications.",
    )
    parser.add_argument(
        "--corners",
        default="",
        help="Optional comma-separated list of corner IDs to run (e.g. global,tech_ai).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch and summarize without posting to Discord or updating seen state.",
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Skip Gemini API calls and use extractive top headlines (useful for offline testing).",
    )
    parser.add_argument(
        "--skip-state",
        action="store_true",
        help="Ignore previously seen items when filtering stories.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    only_corners = [c.strip() for c in args.corners.split(",") if c.strip()] or None
    config = load_config(args.config)
    run_pipeline(
        config,
        only_corners=only_corners,
        state_path=args.state_file,
        web_dir=args.web_dir.strip() or None,
        web_url=args.web_url.strip() or None,
        dry_run=args.dry_run,
        no_llm=args.no_llm,
        skip_state=args.skip_state,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
