"""Static JSON archive publisher for the Daily News Bot Web Reader."""

from __future__ import annotations

from datetime import datetime
import json
import logging
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from news_bot.models import CornerSummary, DigestPayload

logger = logging.getLogger(__name__)


def _serialize_corner(corner: CornerSummary) -> dict[str, Any]:
    return {
        "id": corner.corner_id,
        "name": corner.name,
        "emoji": corner.emoji,
        "color": f"#{corner.color:06x}",
        "language": corner.language,
        "tldr": corner.tldr,
        "model_used": corner.model_used,
        "fetched_count": corner.fetched_count,
        "stories": [
            {
                "headline": s.headline,
                "summary": s.summary,
                "why_it_matters": s.why_it_matters,
                "source_name": s.source_name,
                "url": s.url,
                "tags": list(s.tags),
            }
            for s in corner.stories
        ],
    }


def serialize_digest(digest: DigestPayload) -> dict[str, Any]:
    """Convert a DigestPayload into the JSON schema consumed by the web reader."""
    tz = ZoneInfo(digest.timezone_name)
    local_dt = digest.generated_at.astimezone(tz)
    date_id = local_dt.strftime("%Y-%m-%d")

    return {
        "date": date_id,
        "display_date": local_dt.strftime("%A, %B %d, %Y"),
        "display_time": local_dt.strftime("%H:%M %Z"),
        "generated_at": digest.generated_at.isoformat(),
        "timezone": digest.timezone_name,
        "total_stories": sum(len(c.stories) for c in digest.corners),
        "corners": [_serialize_corner(c) for c in digest.corners],
    }


def publish_web_edition(
    digest: DigestPayload,
    site_dir: str | Path,
    *,
    max_archive_days: int = 90,
) -> Path:
    """Write today's edition JSON, update latest.json, and rebuild the archive index."""
    root = Path(site_dir)
    data_dir = root / "data"
    editions_dir = data_dir / "editions"
    editions_dir.mkdir(parents=True, exist_ok=True)

    edition = serialize_digest(digest)
    date_id = edition["date"]
    edition_path = editions_dir / f"{date_id}.json"

    # Merge with existing same-day edition if a partial --corners run was triggered
    if edition_path.exists():
        try:
            existing = json.loads(edition_path.read_text(encoding="utf-8"))
            existing_corners = existing.get("corners", [])
            new_by_id = {c["id"]: c for c in edition["corners"]}
            merged: list[dict[str, Any]] = []
            seen_ids: set[str] = set()
            for old in existing_corners:
                cid = old.get("id")
                if cid in new_by_id:
                    merged.append(new_by_id[cid])
                    seen_ids.add(cid)
                else:
                    merged.append(old)
                    seen_ids.add(cid)
            for c in edition["corners"]:
                if c["id"] not in seen_ids:
                    merged.append(c)
            edition["corners"] = merged
            edition["total_stories"] = sum(len(c.get("stories", [])) for c in merged)
        except (json.JSONDecodeError, OSError):
            pass

    serialized = json.dumps(edition, ensure_ascii=False, indent=2) + "\n"
    edition_path.write_text(serialized, encoding="utf-8")

    # Rebuild archive manifest sorted newest-first and prune beyond max_archive_days
    edition_files = sorted(editions_dir.glob("*.json"), reverse=True)
    if len(edition_files) > max_archive_days:
        for stale in edition_files[max_archive_days:]:
            stale.unlink(missing_ok=True)
        edition_files = edition_files[:max_archive_days]

    archive_entries: list[dict[str, Any]] = []
    latest_payload: dict[str, Any] | None = None

    for path in edition_files:
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if latest_payload is None:
            latest_payload = item
        archive_entries.append(
            {
                "date": item.get("date", path.stem),
                "display_date": item.get("display_date", path.stem),
                "total_stories": item.get("total_stories", 0),
                "corners": [
                    {
                        "id": c.get("id", ""),
                        "name": c.get("name", ""),
                        "emoji": c.get("emoji", "📰"),
                        "count": len(c.get("stories", [])),
                    }
                    for c in item.get("corners", [])
                ],
            }
        )

    if latest_payload is not None:
        (data_dir / "latest.json").write_text(
            json.dumps(latest_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    index_payload = {
        "updated_at": datetime.now(ZoneInfo(digest.timezone_name)).isoformat(),
        "latest_date": archive_entries[0]["date"] if archive_entries else date_id,
        "editions": archive_entries,
    }
    (data_dir / "index.json").write_text(
        json.dumps(index_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    logger.info(
        "Published web edition %s (%d archive edition(s) indexed) to %s",
        date_id,
        len(archive_entries),
        data_dir,
    )
    return edition_path


def load_recent_covered_stories(
    site_dir: str | Path,
    corner_id: str,
    *,
    lookback_days: int = 6,
    exclude_date: str | None = None,
    max_stories: int = 35,
) -> list[dict[str, Any]]:
    """Load recent covered headlines & short summaries for a corner from saved web editions."""
    editions_dir = Path(site_dir) / "data" / "editions"
    if not editions_dir.exists():
        return []

    edition_files = sorted(editions_dir.glob("*.json"), reverse=True)
    recent: list[dict[str, Any]] = []
    days_scanned = 0

    for path in edition_files:
        ed_date = path.stem
        if exclude_date and ed_date == exclude_date:
            continue
        if days_scanned >= lookback_days:
            break
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        days_scanned += 1
        for corner in payload.get("corners", []):
            if corner.get("id") != corner_id:
                continue
            for story in corner.get("stories", []):
                headline = str(story.get("headline", "")).strip()
                if not headline:
                    continue
                recent.append(
                    {
                        "date": str(payload.get("date", ed_date)),
                        "headline": headline,
                        "summary": str(story.get("summary", "")).strip()[:140],
                        "url": str(story.get("url", "")).strip(),
                        "tags": list(story.get("tags", [])),
                    }
                )
                if len(recent) >= max_stories:
                    return recent
    return recent

