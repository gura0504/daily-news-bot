"""Lightweight JSON state store to avoid repeating stories across consecutive days."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from news_bot.models import NewsItem


class StateStore:
    """Tracks previously sent item IDs with automatic expiration."""

    def __init__(self, path: str | Path, retention_days: int = 7) -> None:
        self.path = Path(path)
        self.retention_days = retention_days
        self._seen: dict[str, str] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self._seen = {}
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("seen"), dict):
                self._seen = {str(k): str(v) for k, v in data["seen"].items()}
            elif isinstance(data, dict):
                self._seen = {str(k): str(v) for k, v in data.items()}
            else:
                self._seen = {}
        except (json.JSONDecodeError, OSError):
            self._seen = {}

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
        return before - len(kept)

    def is_seen(self, item: NewsItem) -> bool:
        return item.item_id in self._seen

    def filter_unseen(self, items: list[NewsItem]) -> list[NewsItem]:
        """Filter out items already sent in recent runs, plus in-batch duplicates."""
        result: list[NewsItem] = []
        batch_ids: set[str] = set()
        for item in items:
            iid = item.item_id
            if iid in self._seen or iid in batch_ids:
                continue
            batch_ids.add(iid)
            result.append(item)
        return result

    def mark_seen(self, items: list[NewsItem], now: datetime | None = None) -> None:
        ts = (now or datetime.now(timezone.utc)).isoformat()
        for item in items:
            self._seen[item.item_id] = ts

    def mark_urls_seen(self, urls: list[str], now: datetime | None = None) -> None:
        ts = (now or datetime.now(timezone.utc)).isoformat()
        for url in urls:
            dummy = NewsItem(title="", url=url, source_name="")
            self._seen[dummy.item_id] = ts

    def save(self) -> None:
        self.prune()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "seen": self._seen,
        }
        self.path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
