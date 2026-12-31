"""Multilingual (EN / ZH / JA) headline normalization, similarity matching, and story clustering."""

from __future__ import annotations

import re
import unicodedata

from news_bot.models import NewsItem

# Common trailing outlet attributions appended by Google News & syndicators
_OUTLET_SUFFIX_RE = re.compile(
    r"(?:\s*[-–—|｜]\s*[^-–—|｜]{2,40}|\s*[（(][^（）()]{2,35}[）)])\s*$"
)
# Quoted song, album, anime, or event titles across JP/ZH/EN
_QUOTED_TITLE_RE = re.compile(r"[「『《〈\"]([^「」『』《》〈〉\"]{2,40})[」』》〉\"]")
_WORD_RE = re.compile(r"[a-z0-9][a-z0-9+.#:-]{1,}", re.IGNORECASE)
_CJK_RUN_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]+")

_EN_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "from", "that", "this", "into", "over", "after",
        "before", "will", "says", "said", "new", "news", "first", "about", "more",
        "their", "its", "has", "have", "are", "was", "were", "not", "but", "out",
        "all", "now", "how", "why", "what", "when", "who", "live", "video",
    }
)

# Very generic Japanese/Chinese news filler tokens that shouldn't alone trigger a match
_GENERIC_QUOTES = frozenset(
    {
        "新曲", "公開", "決定", "発表", "開催", "発売", "動画あり", "ライブ", "ツアー",
        "live", "tour", "new", "mv", "update",
    }
)


def strip_outlet_suffix(title: str) -> str:
    """Remove trailing outlet names like ' - ナタリー' or '（Billboard JAPAN）'."""
    text = unicodedata.normalize("NFKC", title or "").strip()
    # Strip up to two stacked suffixes (e.g., "（Billboard JAPAN） - Yahoo!ニュース")
    for _ in range(2):
        cleaned = _OUTLET_SUFFIX_RE.sub("", text).strip()
        if cleaned and len(cleaned) >= 8 and cleaned != text:
            text = cleaned
        else:
            break
    return text


def extract_quoted_titles(title: str) -> set[str]:
    """Extract normalized distinctive titles inside 「」『』《》"" quotes."""
    normalized = unicodedata.normalize("NFKC", title or "")
    results: set[str] = set()
    for match in _QUOTED_TITLE_RE.findall(normalized):
        cleaned = re.sub(r"\s+", "", match).lower().strip("!?:.,・-")
        if len(cleaned) >= 2 and cleaned not in _GENERIC_QUOTES:
            results.add(cleaned)
    return results


def extract_signature_tokens(title: str) -> set[str]:
    """Extract mixed alphanumeric words + CJK character bi-grams for multilingual similarity."""
    cleaned = strip_outlet_suffix(title).lower()
    tokens: set[str] = set()

    for word in _WORD_RE.findall(cleaned):
        w = word.strip(".:-").lower()
        if len(w) >= 2 and w not in _EN_STOPWORDS:
            tokens.add(f"w:{w}")

    for run in _CJK_RUN_RE.findall(cleaned):
        if len(run) == 1:
            tokens.add(f"c:{run}")
        else:
            for i in range(len(run) - 1):
                tokens.add(f"c:{run[i : i + 2]}")

    return tokens


def headline_similarity(title_a: str, title_b: str) -> tuple[float, float]:
    """Return (jaccard, containment) similarity scores in [0.0, 1.0]."""
    toks_a = extract_signature_tokens(title_a)
    toks_b = extract_signature_tokens(title_b)
    if not toks_a or not toks_b:
        return 0.0, 0.0
    inter = len(toks_a & toks_b)
    union = len(toks_a | toks_b)
    smaller = min(len(toks_a), len(toks_b))
    return (inter / union if union else 0.0), (inter / smaller if smaller else 0.0)


def is_similar_headline(title_a: str, title_b: str) -> bool:
    """Return True if two headlines very likely describe the same story/press release."""
    clean_a = strip_outlet_suffix(title_a).lower()
    clean_b = strip_outlet_suffix(title_b).lower()
    if not clean_a or not clean_b:
        return False
    if clean_a == clean_b:
        return True

    toks_a = extract_signature_tokens(clean_a)
    toks_b = extract_signature_tokens(clean_b)
    if not toks_a or not toks_b:
        return False

    inter = len(toks_a & toks_b)
    union = len(toks_a | toks_b)
    smaller = min(len(toks_a), len(toks_b))
    jaccard = inter / union if union else 0.0
    containment = inter / smaller if smaller else 0.0

    # Prevent tiny 1-2 token titles (e.g. "Story A" vs "Story B") from colliding
    if smaller >= 3 and inter >= 3:
        if jaccard >= 0.40 or containment >= 0.60:
            return True
        if inter >= 8 and containment >= 0.45:
            return True

    # High-precision signal: same distinctive quoted work title (e.g., 「ありがとう青春」, 「盗作」, 「WARNING!!」)
    # plus at least one shared context token (artist/band/subject)
    quotes_a = extract_quoted_titles(title_a)
    quotes_b = extract_quoted_titles(title_b)
    shared_quotes = quotes_a & quotes_b
    if shared_quotes:
        if containment >= 0.30 or inter >= 3 or any(len(q) >= 4 for q in shared_quotes):
            return True

    return False


def _representative_rank(item: NewsItem) -> tuple[int, int, int, int, int]:
    """Score a candidate inside a duplicate cluster to pick the cleanest representative."""
    is_direct = 0 if "news.google.com" in item.url.lower() else 1
    return (
        1 if item.priority else 0,
        is_direct,
        item.score or 0,
        len(item.summary or ""),
        int(item.published_at.timestamp()) if item.published_at else 0,
    )


def cluster_candidates(items: list[NewsItem]) -> list[NewsItem]:
    """Merge same-day duplicate coverage into one representative per event with outlet counts."""
    clusters: list[list[NewsItem]] = []

    for item in items:
        placed = False
        for cluster in clusters:
            if any(is_similar_headline(item.title, existing.title) for existing in cluster):
                cluster.append(item)
                placed = True
                break
        if not placed:
            clusters.append([item])

    merged: list[NewsItem] = []
    for cluster in clusters:
        best = max(cluster, key=_representative_rank)
        outlets = {c.source_name for c in cluster if c.source_name}
        # For Google News items from the same source_name, count distinct syndicated headlines too
        distinct_urls = []
        seen_urls: set[str] = set()
        for c in cluster:
            if c.url not in seen_urls:
                seen_urls.add(c.url)
                distinct_urls.append(c.url)

        best.priority = any(c.priority for c in cluster)
        best.outlets_covering = max(len(outlets), len(distinct_urls))
        best.duplicate_urls = [u for u in distinct_urls if u != best.url]
        best.duplicate_titles = [c.title for c in cluster if c.title and c.title != best.title]
        merged.append(best)

    return merged
