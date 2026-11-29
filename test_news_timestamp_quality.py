from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent
ANDROID_PYTHON = ROOT / "android" / "app" / "src" / "main" / "python"
MODULES = [
    pytest.param(ROOT / "news_analyzer.py", "_nova_news_time_desktop", id="desktop"),
    pytest.param(ANDROID_PYTHON / "news_analyzer.py", "_nova_news_time_android", id="android"),
]
AS_OF = "2026-11-29T14:00:00Z"


def _load_module(path: Path, name: str):
    if name in sys.modules:
        return sys.modules[name]
    if str(ANDROID_PYTHON) not in sys.path:
        sys.path.insert(0, str(ANDROID_PYTHON))
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load news analyzer at {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _score(module, row):
    module.score_text_sentiment = lambda _text: 0.5
    return module.news_event_score(pd.DataFrame([row]), target="btc", as_of=AS_OF)


def _headline(**timestamps):
    return {
        "title": "Bitcoin price rallies as ETF inflows lift the crypto market",
        "description": "Bitcoin market price and ETF demand improve.",
        "source": "CoinDesk",
        **timestamps,
    }


@pytest.mark.parametrize("path,module_name", MODULES)
def test_valid_publication_time_is_preferred_over_provider_time(path, module_name):
    module = _load_module(path, module_name)
    result = _score(module, _headline(
        published_at="2026-11-29T13:00:00Z",
        available_at="2026-11-29T13:59:00Z",
    ))

    assert result["article_count"] == 1
    article = result["articles"][0]
    assert article["freshness_basis"] == "published_at"
    assert article["freshness_weight"] == pytest.approx(0.5 ** (1 / 36), abs=1e-5)
    assert result["timestamp_fallback_count"] == 0


@pytest.mark.parametrize("path,module_name", MODULES)
def test_missing_publication_time_uses_penalized_provider_availability(path, module_name):
    module = _load_module(path, module_name)
    result = _score(module, _headline(
        published_at=None,
        available_at="2026-11-29T12:00:00Z",
        ingested_at="2026-11-29T12:00:05Z",
    ))

    assert result["article_count"] == 1
    article = result["articles"][0]
    assert article["freshness_basis"] == "available_at_fallback"
    assert article["freshness_weight"] == pytest.approx(0.35 * (0.5 ** (2 / 36)), abs=1e-5)
    assert result["timestamp_fallback_count"] == 1


@pytest.mark.parametrize("path,module_name", MODULES)
def test_article_without_any_usable_timestamp_is_not_scored_as_fresh(path, module_name):
    module = _load_module(path, module_name)
    result = _score(module, _headline(
        published_at="not-a-timestamp",
        available_at=None,
        ingested_at=None,
    ))

    assert result["article_count"] == 0
    assert result["unknown_timestamp_filtered"] == 1
    assert result["timestamp_fallback_count"] == 0


@pytest.mark.parametrize("path,module_name", MODULES)
def test_future_publication_time_is_excluded_at_the_decision_cutoff(path, module_name):
    module = _load_module(path, module_name)
    result = _score(module, _headline(
        published_at="2026-11-29T14:01:00Z",
        available_at="2026-11-29T13:59:00Z",
    ))

    assert result["article_count"] == 0
    assert result["future_filtered"] == 1


@pytest.mark.parametrize("path,module_name", MODULES)
def test_future_provider_availability_is_excluded_even_with_old_publication(path, module_name):
    module = _load_module(path, module_name)
    result = _score(module, _headline(
        published_at="2026-11-29T13:00:00Z",
        available_at="2026-11-29T14:01:00Z",
    ))

    assert result["article_count"] == 0
    assert result["future_filtered"] == 1


@pytest.mark.parametrize("path,module_name", MODULES)
def test_news_older_than_fourteen_days_is_excluded(path, module_name):
    module = _load_module(path, module_name)
    result = _score(module, _headline(
        published_at="2026-11-14T13:59:00Z",
        available_at="2026-11-14T14:00:00Z",
    ))

    assert result["article_count"] == 0
    assert result["stale_filtered"] == 1
