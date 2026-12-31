"""Lightweight JSON state store with URL + fuzzy title deduplication across days."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from news_bot.dedup import is_similar_headline, strip_outlet_suffix
from news_bot.models import NewsItem


class StateStore:
    """Tracks previously sent item URLs and titles with automatic TTL expiration."""

    def __init__(self, path: str | Path, retention_days: int = 7) -> None:
        self.path = Path(path)
        self.retention_days = retention_days
        self._seen: dict[str, str] = {}
        self._seen_titles: list[dict[str, str]] = []
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self._seen = {}
            self._seen_titles = []
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("seen"), dict):
                self._seen = {str(k): str(v) for k, v in data["seen"].items()}
                raw_titles = data.get("seen_titles", [])
                self._seen_titles = [
                    {
                        "title": str(entry.get("title", "")),
                        "ts": str(entry.get("ts", "")),
                        "corner_id": str(entry.get("corner_id", "")),
                    }
                    for entry in raw_titles
                    if isinstance(entry, dict) and entry.get("title") and entry.get("ts")
                ]
            elif isinstance(data, dict):
                self._seen = {str(k): str(v) for k, v in data.items()}
                self._seen_titles = []
            else:
                self._seen = {}
                self._seen_titles = []
        except (json.JSONDecodeError, OSError):
            self._seen = {}
            self._seen_titles = []

    def prune(self, now: datetime | None = None) -> int:
        ref = now or datetime.now(timezone.utc)
        cutoff = ref - timedelta(days=self.retention_days)
        before = len(self._seen)
        kept: dict[str, str] = {}
        for item_id, ts in self._seen.items():
            try:
                dt = datetime.fromisoformat(ts)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt >= cutoff:
                    kept[item_id] = ts
            except ValueError:
                continue
        self._seen = kept

        kept_titles: list[dict[str, str]] = []
        for entry in self._seen_titles:
            try:
                dt = datetime.fromisoformat(entry["ts"])
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt >= cutoff:
                    kept_titles.append(entry)
            except (KeyError, ValueError):
                continue
        self._seen_titles = kept_titles
        return before - len(kept)

    def _matches_recent_title(self, title: str, corner_id: str | None = None) -> bool:
        if not title:
            return False
        for entry in self._seen_titles:
            entry_corner = entry.get("corner_id", "")
            if corner_id and entry_corner and entry_corner != corner_id:
                continue
            if is_similar_headline(title, entry["title"]):
                return True
        return False

    def is_seen(self, item: NewsItem, corner_id: str | None = None) -> bool:
        if item.item_id in self._seen:
            return True
        for dup_url in item.duplicate_urls:
            dummy = NewsItem(title="", url=dup_url, source_name="")
            if dummy.item_id in self._seen:
                return True
        if self._matches_recent_title(item.title, corner_id=corner_id):
            return True
        for dup_title in item.duplicate_titles:
            if self._matches_recent_title(dup_title, corner_id=corner_id):
                return True
        return False

    def filter_unseen(
        self,
        items: list[NewsItem],
        *,
        corner_id: str | None = None,
        extra_seen_titles: list[str] | None = None,
    ) -> list[NewsItem]:
        """Filter out items already sent in recent runs (by URL or fuzzy title), plus in-batch duplicates."""
        result: list[NewsItem] = []
        batch_ids: set[str] = set()
        batch_titles: list[str] = []
        archive_titles = [t for t in (extra_seen_titles or []) if t]

        for item in items:
            iid = item.item_id
            if iid in batch_ids or self.is_seen(item, corner_id=corner_id):
                continue
            if any(is_similar_headline(item.title, prev) for prev in archive_titles):
                continue
            if any(is_similar_headline(item.title, prev) for prev in batch_titles):
                continue
            batch_ids.add(iid)
            batch_titles.append(item.title)
            result.append(item)
        return result

    def mark_seen(
        self,
        items: list[NewsItem],
        now: datetime | None = None,
        corner_id: str = "",
    ) -> None:
        ts = (now or datetime.now(timezone.utc)).isoformat()
        for item in items:
            self._seen[item.item_id] = ts
            for dup_url in item.duplicate_urls:
                self._seen[NewsItem(title="", url=dup_url, source_name="").item_id] = ts
            self._append_title(item.title, ts, corner_id)
            for dup_title in item.duplicate_titles:
                self._append_title(dup_title, ts, corner_id)

    def mark_urls_seen(self, urls: list[str], now: datetime | None = None) -> None:
        ts = (now or datetime.now(timezone.utc)).isoformat()
        for url in urls:
            if not url:
                continue
            dummy = NewsItem(title="", url=url, source_name="")
            self._seen[dummy.item_id] = ts

    def mark_delivered(
        self,
        *,
        urls: list[str],
        titles: list[str],
        corner_id: str = "",
        now: datetime | None = None,
    ) -> None:
        """Persist both delivered/related URLs and normalized titles for cross-day fuzzy dedup."""
        ref = now or datetime.now(timezone.utc)
        ts = ref.isoformat()
        self.mark_urls_seen(urls, now=ref)
        for title in titles:
            self._append_title(title, ts, corner_id)

    def _append_title(self, title: str, ts: str, corner_id: str) -> None:
        cleaned = strip_outlet_suffix(title)
        if not cleaned:
            return
        # Avoid storing identical duplicate entries in state JSON
        for existing in self._seen_titles:
            if existing["title"] == cleaned and existing.get("corner_id", "") == corner_id:
                existing["ts"] = ts
                return
        self._seen_titles.append({"title": cleaned, "ts": ts, "corner_id": corner_id})

    def save(self) -> None:
        self.prune()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "seen": self._seen,
            "seen_titles": self._seen_titles,
        }
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
