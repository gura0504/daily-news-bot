"""Tests for Gemini summarizer model fallback and URL grounding."""

from types import SimpleNamespace

from news_bot.config import CornerConfig, SummarizerConfig
from news_bot.models import NewsItem
from news_bot.summarizer.gemini import GeminiSummarizer, _CornerDigestSchema, _StorySchema


class _FakeModelsAPI:
    def __init__(self, fail_models: set[str], payload: _CornerDigestSchema) -> None:
        self.fail_models = fail_models
        self.payload = payload
        self.called_models: list[str] = []
        self.last_contents: str = ""

    def generate_content(self, *, model: str, contents: str, config):
        self.called_models.append(model)
        self.last_contents = contents
        if model in self.fail_models:
            raise RuntimeError(f"404 model {model} not available")
        return SimpleNamespace(parsed=self.payload, text=self.payload.model_dump_json())


def test_gemini_fallback_and_url_grounding():
    fake_schema = _CornerDigestSchema(
        tldr="AI coding tools and open weights lead today's engineering news.",
        stories=[
            _StorySchema(
                source_index=1,
                related_source_indices=[0],
                headline="Open-Weight Coding Model Hits New Benchmark",
                summary="New open-weight model achieves state-of-the-art SWE results.",
                why_it_matters="Developers can self-host high-accuracy coding assistants.",
                tags=["AI", "Coding"],
            ),
            # Out-of-range index should be safely ignored
            _StorySchema(
                source_index=99,
                headline="Hallucinated Index",
                summary="Should be skipped.",
                why_it_matters="Invalid index.",
                tags=[],
            ),
        ],
    )
    fake_models = _FakeModelsAPI(fail_models={"gemini-helium"}, payload=fake_schema)
    fake_client = SimpleNamespace(models=fake_models)

    cfg = SummarizerConfig(models=["gemini-helium", "gemini-3.8-flash", "gemini-3.5-flash-lite"])
    summarizer = GeminiSummarizer(cfg, api_key="test-key", client=fake_client)

    corner = CornerConfig(id="tech_ai", name="Tech & AI", emoji="🤖", max_items=5)
    items = [
        NewsItem(title="Story 0", url="https://example.com/0", source_name="Ars"),
        NewsItem(
            title="Story 1",
            url="https://example.com/1",
            source_name="Hacker News",
            outlets_covering=3,
            duplicate_urls=["https://example.com/1-dup"],
        ),
    ]
    recent_memory = [
        {"date": "2026-12-30", "headline": "Old Story Already Covered", "summary": "Yesterday news."}
    ]

    result = summarizer.summarize_corner(corner, items, recent_stories=recent_memory)
    assert fake_models.called_models == ["gemini-helium", "gemini-3.8-flash"]
    assert result.model_used == "gemini-3.8-flash"
    assert len(result.stories) == 1
    assert result.stories[0].url == "https://example.com/1"
    assert result.stories[0].source_name == "Hacker News"
    assert set(result.stories[0].related_urls) == {"https://example.com/1-dup", "https://example.com/0"}
    assert "ALREADY COVERED IN RECENT EDITIONS" in fake_models.last_contents
    assert "Old Story Already Covered" in fake_models.last_contents
    assert "outlets_covering=3" in fake_models.last_contents

