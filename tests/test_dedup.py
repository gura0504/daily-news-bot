"""Tests for multilingual headline similarity and same-day candidate clustering."""

from news_bot.dedup import cluster_candidates, is_similar_headline, strip_outlet_suffix
from news_bot.models import NewsItem


def test_strip_outlet_suffix():
    assert (
        strip_outlet_suffix("ヨルシカ、ライブ映像作品『ヨルシカLIVE「盗作」』全編公開（Billboard JAPAN） - Yahoo!ニュース")
        == "ヨルシカ、ライブ映像作品『ヨルシカLIVE「盗作」』全編公開"
    )
    assert strip_outlet_suffix("OpenAI ships new coding tool - TechCrunch") == "OpenAI ships new coding tool"


def test_catches_real_syndicated_japanese_music_duplicates():
    pairs = [
        (
            "Ado 新曲「ありがとう青春」由 HoneyWorks 打造 獲選戀愛節目主題曲",
            "HoneyWorksが手掛けたAdoの新曲「ありがとう青春」が主題歌に決定！ - ナタリー",
        ),
        (
            "ヨルシカ 於 YouTube 全篇免費公開《ヨルシカLIVE「盗作」》演唱會影像",
            "ヨルシカのライブ映像作品「ヨルシカLIVE『盗作』」全編をYouTubeで公開 - ナタリー",
        ),
        (
            "CLAN QUEEN新曲「WARNING!!」與動畫《PSYREN -サイレン-》合作MV公開",
            "CLAN QUEEN 推出動畫《PSYREN》合作 MV「WARNING!!」並宣佈橫濱體育館公演",
        ),
        (
            "OddRe: 發行首張同名專輯 並公開全曲試聽預告片與新曲 radio 首播",
            "OddRe: 釋出首張同名專輯全曲預告片 巡迴電台將搶先首播新曲",
        ),
    ]
    for a, b in pairs:
        assert is_similar_headline(a, b), f"Expected duplicate match:\n  A={a}\n  B={b}"


def test_does_not_falsely_merge_distinct_stories_or_new_developments():
    distinct_pairs = [
        (
            "Ado 新曲「ありがとう青春」確定成為節目主題曲",
            "Ado日產體育場公演《Ao》將發行BD/DVD並展開兩週限定劇場上映",
        ),
        (
            "Concerns Rise over Potential Exfiltration of Google AI Model Weights",
            "FBI investigating unauthorized data exfiltration of Google Gemini AI code",
        ),
        (
            "Mrs. GREEN APPLE勇奪第68屆日本唱片大賞四連覇",
            "中島美嘉宣佈暫停演唱工作，明年香港演唱會暫不受影響",
        ),
    ]
    for a, b in distinct_pairs:
        assert not is_similar_headline(a, b), f"Unexpected false positive:\n  A={a}\n  B={b}"


def test_cluster_candidates_merges_and_prefers_direct_url():
    items = [
        NewsItem(
            title="ヨルシカ、ライブ映像作品『ヨルシカLIVE「盗作」』全編公開 - Yahoo!ニュース",
            url="https://news.google.com/rss/articles/CBMi111",
            source_name="最愛藝人追蹤 A",
            priority=True,
        ),
        NewsItem(
            title="ヨルシカのライブ映像作品「ヨルシカLIVE『盗作』」全編をYouTubeで公開 - ナタリー",
            url="https://natalie.mu/music/news/999999",
            source_name="音楽ナタリー",
            summary="Detailed report on the full YouTube premiere.",
        ),
        NewsItem(
            title="milet 第4張專輯推出完全生產限定黑膠唱片",
            url="https://barks.jp/news/1113085",
            source_name="BARKS",
        ),
    ]

    clustered = cluster_candidates(items)
    assert len(clustered) == 2

    yorushika = next(i for i in clustered if "ヨルシカ" in i.title)
    assert yorushika.outlets_covering == 2
    assert yorushika.priority is True
    assert len(yorushika.duplicate_urls) == 1
    assert set([yorushika.url, *yorushika.duplicate_urls]) == {
        "https://news.google.com/rss/articles/CBMi111",
        "https://natalie.mu/music/news/999999",
    }
