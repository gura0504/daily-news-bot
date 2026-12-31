"""Gemini API summarizer using the official google-genai SDK with free-tier fallback."""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from news_bot.config import CornerConfig, SummarizerConfig
from news_bot.models import CornerSummary, DigestStory, NewsItem
from news_bot.summarizer.base import BaseSummarizer

logger = logging.getLogger(__name__)

MAX_CANDIDATE_ITEMS = 55


class _StorySchema(BaseModel):
    source_index: int = Field(
        description="Index [0..N-1] of the primary source item from the candidate list."
    )
    related_source_indices: list[int] = Field(
        default_factory=list,
        description=(
            "All OTHER candidate indices [0..N-1] covering the exact same event/announcement "
            "that were merged into this story (used so duplicate links are not repeated tomorrow)."
        ),
    )
    headline: str = Field(
        description="Crisp, specific headline (max 110 characters, no clickbait)."
    )
    summary: str = Field(
        description="1 to 2 concise sentences summarizing what happened and key facts/numbers."
    )
    why_it_matters: str = Field(
        description="1 short sentence explaining the practical impact or takeaway."
    )
    tags: list[str] = Field(
        default_factory=list,
        description="1 to 3 short topic tags (e.g., AI, Security, Economy, Release).",
    )


class _CornerDigestSchema(BaseModel):
    tldr: str = Field(
        description="1 to 2 sentences capturing the overarching theme across this corner today."
    )
    stories: list[_StorySchema] = Field(
        description="Top deduplicated, high-signal, genuinely NEW stories ordered by importance."
    )


def build_extractive_summary(
    corner: CornerConfig,
    items: list[NewsItem],
    language: str = "English",
) -> CornerSummary:
    """Fallback summary when running without an LLM key (e.g. offline dry run)."""
    top = items[: corner.max_items]
    stories = [
        DigestStory(
            headline=item.title[:110],
            summary=item.summary or "See source link for full details.",
            why_it_matters="Selected automatically by recency/score (LLM summarization skipped).",
            source_name=item.source_name,
            url=item.url,
            tags=item.tags[:3],
            related_urls=list(item.duplicate_urls),
            related_titles=[item.title, *item.duplicate_titles],
        )
        for item in top
    ]
    tldr = (
        f"Top {len(stories)} headline(s) from {corner.name} "
        f"(gathered from {len(items)} candidate items)."
        if stories
        else f"No fresh stories found for {corner.name} today."
    )
    return CornerSummary(
        corner_id=corner.id,
        name=corner.name,
        emoji=corner.emoji,
        color=corner.color,
        tldr=tldr,
        stories=stories,
        model_used="extractive-fallback",
        fetched_count=len(items),
        discord_webhook_env=corner.discord_webhook_env,
        language=language,
    )


class GeminiSummarizer(BaseSummarizer):
    """Summarizes news corners via Google AI Studio free-tier Gemini models."""

    def __init__(
        self,
        config: SummarizerConfig,
        api_key: str | None = None,
        client: Any | None = None,
    ) -> None:
        self.config = config
        self._api_key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if client is not None:
            self._client = client
        else:
            if not self._api_key:
                raise RuntimeError(
                    "GEMINI_API_KEY environment variable is not set. "
                    "Get a free key at https://aistudio.google.com/apikey"
                )
            self._client = genai.Client(
                api_key=self._api_key,
                http_options=types.HttpOptions(timeout=40_000),
            )

        env_model = os.environ.get("GEMINI_MODEL", "").strip()
        models = list(config.models)
        if env_model:
            models = [env_model] + [m for m in models if m != env_model]
        self.models = models or ["gemini-helium", "gemini-3.8-flash", "gemini-3.5-flash-lite"]

    def _build_prompt(
        self,
        corner: CornerConfig,
        candidates: list[NewsItem],
        language: str,
        recent_stories: list[dict[str, Any]] | None = None,
    ) -> tuple[str, str]:
        is_zh = any(tok in (language or "").lower() for tok in ("chinese", "zh", "中文", "繁體", "简体"))
        update_tag = "[追蹤更新]" if is_zh else "[Update]"

        system_instruction = (
            "You are a sharp, objective daily news editor curating a high-signal, NOVELTY-FIRST morning briefing.\n"
            f"- Write all output in {language}.\n"
            "- Merge duplicate coverage of the same event across outlets into ONE story, and list ALL merged duplicate indices in `related_source_indices`.\n"
            "- Prioritize genuinely NEW, high-value developments (stories with `outlets_covering>=2` or high community `score` are strong value signals).\n"
            "- STRICT ANTI-REPETITION RULE: If an `ALREADY COVERED RECENTLY` list is provided, DO NOT repeat the same event, release, MV, or announcement even if reported by a different outlet, phrasing, or language.\n"
            f"- ONLY revisit a recently covered topic if there is a concrete, material NEW development (e.g., actual release launch, new ticket/tour dates, official investigation, cancellation, or major reversal). If so, start the headline with `{update_tag}` and focus ONLY on what is newly announced.\n"
            "- QUALITY OVER COUNT: Prefer returning FEWER truly fresh, valuable stories rather than padding up to the target count with recycled press releases, clickbait, listicles, or promotional fluff.\n"
            "- Be strictly factual and grounded ONLY in the candidate items provided.\n"
            "- Always reference each story using its exact integer `source_index` from the candidate list."
        )

        lines: list[str] = [
            f"Corner: {corner.name}",
            f"Target number of stories: up to {corner.max_items} (return fewer if fewer genuinely NEW, high-signal stories exist).",
        ]
        if corner.focus_instructions:
            lines.append(f"Corner focus guidelines:\n{corner.focus_instructions}")

        if recent_stories:
            lines.append(
                "\nALREADY COVERED IN RECENT EDITIONS (DO NOT REPEAT unless there is a material NEW development):"
            )
            for rec in recent_stories[:30]:
                rec_date = rec.get("date", "")
                rec_headline = rec.get("headline", "")
                rec_summary = rec.get("summary", "")
                brief = f" — {rec_summary}" if rec_summary else ""
                lines.append(f"  - [{rec_date}] {rec_headline}{brief}")

        lines.append("\nCandidate items:")
        for idx, item in enumerate(candidates):
            meta_parts = [f"source={item.source_name}"]
            if item.priority:
                meta_parts.append("PRIORITY_WATCHLIST")
            if item.outlets_covering > 1:
                meta_parts.append(f"outlets_covering={item.outlets_covering}")
            if item.score is not None:
                meta_parts.append(f"score={item.score}")
            if item.published_at is not None:
                meta_parts.append(f"published={item.published_at.strftime('%Y-%m-%d %H:%M UTC')}")
            meta = ", ".join(meta_parts)
            snippet = f" | Snippet: {item.summary}" if item.summary else ""
            lines.append(f"[{idx}] {item.title} ({meta}){snippet}")

        return system_instruction, "\n".join(lines)

    def _call_model(self, model_name: str, system_instruction: str, user_prompt: str) -> _CornerDigestSchema:
        response = self._client.models.generate_content(
            model=model_name,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=self.config.temperature,
                response_mime_type="application/json",
                response_schema=_CornerDigestSchema,
                thinking_config=types.ThinkingConfig(thinking_level="LOW"),
            ),
        )

        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, _CornerDigestSchema):
            return parsed

        raw_text = (getattr(response, "text", None) or "").strip()
        if not raw_text:
            raise ValueError(f"Model {model_name} returned an empty response.")
        return _CornerDigestSchema.model_validate(json.loads(raw_text))

    def summarize_corner(
        self,
        corner: CornerConfig,
        items: list[NewsItem],
        language: str = "English",
        recent_stories: list[dict[str, Any]] | None = None,
    ) -> CornerSummary:
        if not items:
            return CornerSummary(
                corner_id=corner.id,
                name=corner.name,
                emoji=corner.emoji,
                color=corner.color,
                tldr=f"No new stories matched {corner.name} in the last {corner.lookback_hours}h.",
                stories=[],
                model_used="none",
                fetched_count=0,
                discord_webhook_env=corner.discord_webhook_env,
                language=language,
            )

        candidates = items[:MAX_CANDIDATE_ITEMS]
        system_instruction, user_prompt = self._build_prompt(
            corner, candidates, language, recent_stories=recent_stories
        )

        last_error: Exception | None = None
        parsed: _CornerDigestSchema | None = None
        used_model = ""

        retry_delays = (4.0, 10.0)
        for model_name in self.models:
            for attempt in range(len(retry_delays) + 1):
                try:
                    logger.info(
                        "Summarizing corner [%s] (%d candidates, %d recent memory items) with model %s (attempt %d)",
                        corner.id,
                        len(candidates),
                        len(recent_stories or []),
                        model_name,
                        attempt + 1,
                    )
                    parsed = self._call_model(model_name, system_instruction, user_prompt)
                    used_model = model_name
                    break
                except Exception as exc:
                    last_error = exc
                    err_str = str(exc).lower()
                    is_transient = any(
                        token in err_str for token in ("429", "rate", "quota", "503", "unavailable", "timeout", "overloaded")
                    )
                    logger.warning(
                        "Gemini call failed on %s (attempt %d): %s",
                        model_name,
                        attempt + 1,
                        exc,
                    )
                    if is_transient and attempt < len(retry_delays):
                        time.sleep(retry_delays[attempt])
                        continue
                    break
            if parsed is not None:
                break

        if parsed is None:
            raise RuntimeError(
                f"All Gemini models failed for corner {corner.id!r} "
                f"(tried {', '.join(self.models)}): {last_error}"
            )

        # Promote the working model to the front for subsequent corners in this run
        if used_model and used_model in self.models and self.models[0] != used_model:
            self.models = [used_model] + [m for m in self.models if m != used_model]

        stories: list[DigestStory] = []
        used_indices: set[int] = set()
        for entry in parsed.stories:
            idx = entry.source_index
            if idx < 0 or idx >= len(candidates) or idx in used_indices:
                continue
            used_indices.add(idx)
            src = candidates[idx]

            # Collect all cluster duplicates + Gemini-identified merged duplicate URLs/titles
            related_urls: list[str] = list(src.duplicate_urls)
            related_titles: list[str] = [src.title, *src.duplicate_titles]
            for rel_idx in entry.related_source_indices:
                if 0 <= rel_idx < len(candidates) and rel_idx != idx:
                    used_indices.add(rel_idx)
                    rel_item = candidates[rel_idx]
                    related_urls.append(rel_item.url)
                    related_urls.extend(rel_item.duplicate_urls)
                    related_titles.append(rel_item.title)
                    related_titles.extend(rel_item.duplicate_titles)

            stories.append(
                DigestStory(
                    headline=entry.headline.strip(),
                    summary=entry.summary.strip(),
                    why_it_matters=entry.why_it_matters.strip(),
                    source_name=src.source_name,
                    url=src.url,
                    tags=[t.strip() for t in entry.tags if t.strip()][:3],
                    related_urls=list(dict.fromkeys(u for u in related_urls if u and u != src.url)),
                    related_titles=list(dict.fromkeys(t for t in related_titles if t)),
                )
            )
            if len(stories) >= corner.max_items:
                break

        return CornerSummary(
            corner_id=corner.id,
            name=corner.name,
            emoji=corner.emoji,
            color=corner.color,
            tldr=parsed.tldr.strip(),
            stories=stories,
            model_used=used_model,
            fetched_count=len(items),
            discord_webhook_env=corner.discord_webhook_env,
            language=language,
        )
