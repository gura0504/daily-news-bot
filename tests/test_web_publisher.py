"""Tests for static web edition archive publisher."""

from datetime import datetime, timezone
import json

from news_bot.models import CornerSummary, DigestPayload, DigestStory
from news_bot.web_publisher import load_recent_covered_stories, publish_web_edition


def _make_digest(day: int, corner_id: str, headline: str, language: str = "English") -> DigestPayload:
    return DigestPayload(
        generated_at=datetime(2026, 12, day, 0, 5, tzinfo=timezone.utc),
        timezone_name="Asia/Hong_Kong",
        corners=[
            CornerSummary(
                corner_id=corner_id,
                name="全球重點新聞" if corner_id == "global" else "Tech & AI",
                emoji="🌐" if corner_id == "global" else "🤖",
                color=0x2563EB,
                tldr=f"Summary for {corner_id} on day {day}.",
                language=language,
                model_used="gemini-helium",
                fetched_count=20,
                stories=[
                    DigestStory(
                        headline=headline,
                        summary="Concise story summary.",
                        why_it_matters="Key takeaway.",
                        source_name="BBC",
                        url=f"https://example.com/{corner_id}/{day}",
                        tags=["World"],
                    )
                ],
            )
        ],
    )


def test_publish_web_edition_merges_same_day_and_indexes_archive(tmp_path):
    # Day 27 edition
    publish_web_edition(_make_digest(27, "global", "Day 27 Headline", "Traditional Chinese"), tmp_path)
    # Day 28 partial run 1 (global) + partial run 2 (tech_ai)
    publish_web_edition(_make_digest(28, "global", "Day 28 Global", "Traditional Chinese"), tmp_path)
    publish_web_edition(_make_digest(28, "tech_ai", "Day 28 Tech", "English"), tmp_path)

    latest = json.loads((tmp_path / "data" / "latest.json").read_text(encoding="utf-8"))
    index = json.loads((tmp_path / "data" / "index.json").read_text(encoding="utf-8"))

    assert latest["date"] == "2026-12-28"
    assert [c["id"] for c in latest["corners"]] == ["global", "tech_ai"]
    assert latest["total_stories"] == 2
    assert index["latest_date"] == "2026-12-28"
    assert [e["date"] for e in index["editions"]] == ["2026-12-28", "2026-12-27"]

    recent_global = load_recent_covered_stories(tmp_path, "global", lookback_days=5)
    assert [r["headline"] for r in recent_global] == ["Day 28 Global", "Day 27 Headline"]
    recent_tech = load_recent_covered_stories(tmp_path, "tech_ai", lookback_days=5)
    assert [r["headline"] for r in recent_tech] == ["Day 28 Tech"]
