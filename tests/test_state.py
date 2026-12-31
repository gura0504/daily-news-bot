"""Tests for deduplication StateStore."""

from datetime import datetime, timedelta, timezone

from news_bot.models import NewsItem
from news_bot.state import StateStore


def test_state_filter_save_and_prune(tmp_path):
    state_file = tmp_path / "seen_items.json"
    store = StateStore(state_file, retention_days=7)

    now = datetime(2026, 12, 28, 0, 0, tzinfo=timezone.utc)
    item1 = NewsItem(title="Story A", url="https://example.com/a/", source_name="BBC")
    item2 = NewsItem(title="Story A dup", url="https://EXAMPLE.com/a", source_name="NPR")
    item3 = NewsItem(title="Story B", url="https://example.com/b", source_name="HN")

    # In-batch URL normalization deduplication
    fresh = store.filter_unseen([item1, item2, item3])
    assert len(fresh) == 2

    # Mark old item and new item, verify pruning
    store.mark_seen([item1], now=now - timedelta(days=10))
    store.mark_seen([item3], now=now)
    store.save()

    reloaded = StateStore(state_file, retention_days=7)
    pruned = reloaded.prune(now=now)
    assert pruned == 0  # already pruned during save()
    assert not reloaded.is_seen(item1)
    assert reloaded.is_seen(item3)


def test_state_fuzzy_title_dedup_across_different_urls(tmp_path):
    state_file = tmp_path / "seen_items.json"
    store = StateStore(state_file, retention_days=7)
    now = datetime(2026, 12, 30, 0, 0, tzinfo=timezone.utc)

    store.mark_delivered(
        urls=["https://news.google.com/rss/articles/CBMiAAA"],
        titles=["Ado 新曲「ありがとう青春」由 HoneyWorks 打造 獲選戀愛節目主題曲"],
        corner_id="music",
        now=now,
    )
    store.save()

    reloaded = StateStore(state_file, retention_days=7)
    syndicated_copy = NewsItem(
        title="HoneyWorksが手掛けたAdoの新曲「ありがとう青春」が主題歌に決定 - ナタリー",
        url="https://news.google.com/rss/articles/CBMiBBB",
        source_name="最愛藝人追蹤 A",
    )
    brand_new = NewsItem(
        title="Mrs. GREEN APPLE勇奪第68屆日本唱片大賞四連覇",
        url="https://barks.jp/news/1113170",
        source_name="BARKS",
    )

    fresh = reloaded.filter_unseen([syndicated_copy, brand_new], corner_id="music")
    assert [i.title for i in fresh] == [brand_new.title]

