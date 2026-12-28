"""Tests for YAML configuration loading and corner selection."""

from pathlib import Path

import pytest

from news_bot.config import load_config

REPO_CONFIG = Path(__file__).resolve().parents[1] / "config" / "corners.yaml"


def test_load_default_corners_yaml():
    cfg = load_config(REPO_CONFIG)
    assert cfg.timezone == "Asia/Hong_Kong"
    assert cfg.summarizer.provider == "gemini"
    assert len(cfg.summarizer.models) >= 2

    enabled = cfg.get_enabled_corners()
    enabled_ids = [c.id for c in enabled]
    assert enabled_ids == ["global", "tech_ai", "music"]
    assert enabled[0].language == "Traditional Chinese (繁體中文)"
    assert enabled[1].language is None
    assert enabled[2].language == "Traditional Chinese (繁體中文)"

    all_ids = {c.id for c in cfg.corners}
    assert {"global", "tech_ai", "stocks", "politics", "music", "live_shows", "restaurants"}.issubset(all_ids)


def test_select_specific_corners_including_disabled():
    cfg = load_config(REPO_CONFIG)
    selected = cfg.get_enabled_corners(["stocks", "music"])
    assert [c.id for c in selected] == ["stocks", "music"]


def test_unknown_corner_raises():
    cfg = load_config(REPO_CONFIG)
    with pytest.raises(ValueError, match="Unknown corner id"):
        cfg.get_enabled_corners(["nonexistent"])
