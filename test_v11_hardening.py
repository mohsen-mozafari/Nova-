import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest


def _df(n=120):
    idx = pd.date_range("2025-01-01", periods=n, freq="D", tz="UTC")
    close = 100 * np.cumprod(1 + np.linspace(0.001, 0.002, n))
    return pd.DataFrame({"date": idx, "open": close, "high": close*1.01, "low": close*.99, "close": close, "volume": np.full(n, 1000.0)})


def test_learning_requires_ready_context(monkeypatch):
    import multi_factor
    calls = []
    monkeypatch.setattr("trade_journal.load_learned_weights", lambda **kwargs: calls.append(kwargs) or {"تکنیکال خودِ نماد": {"weight": 5}})
    r = multi_factor.AnalysisReport("BTC/Nobitex")
    r.add(multi_factor.FactorResult("تکنیکال خودِ نماد", 0.5, 1.0, "x"))
    r.regime = "unknown"
    r.finalize()
    assert calls == []
    assert r.metadata["learning_applied"] is False


def test_exact_learning_context_is_used(monkeypatch):
    import multi_factor
    seen = {}
    def loader(**kwargs):
        seen.update(kwargs)
        return {"تکنیکال خودِ نماد": {"weight": 5}, "_learning_selection": {"mode": "exact"}}
    monkeypatch.setattr("trade_journal.load_learned_weights", loader)
    r = multi_factor.AnalysisReport("BTC/Nobitex", metadata={"horizon_days": 7})
    r.regime = "bull"
    r.metadata["learning_context"] = {"symbol": "BTC/Nobitex", "horizon_days": 7, "regime": "bull"}
    r.add(multi_factor.FactorResult("تکنیکال خودِ نماد", 0.5, 1.0, "x"))
    r.finalize()
    assert seen == {"symbol": "BTC/Nobitex", "horizon_days": 7, "regime": "bull", "strict_context": True}
    assert r.metadata["learning_applied"] is True


def test_future_news_is_skipped():
    from news_analyzer import news_event_score
    df = pd.DataFrame([
        {"title": "Gold prices rally today as demand improves", "description": "Bullish market demand lifts gold prices", "published_at": "2025-01-01T10:00:00Z", "source": "A"},
        {"title": "Gold market crash tomorrow as prices plunge", "description": "Bearish outlook for gold prices after market selloff", "published_at": "2025-01-02T10:00:00Z", "source": "B"},
    ])
    out = news_event_score(df, target="gold", as_of="2025-01-01T12:00:00Z")
    assert out["article_count"] == 1  # only the relevant article available at as_of is scored
    assert out["input_article_count"] == 2
    assert out["deduplicated_article_count"] == 2
    assert out["future_filtered"] == 1
    assert out["score"] > -0.5  # future bearish article must not dominate the score


def test_historical_live_rss_is_blocked():
    import runtime_config
    from news_analyzer import fetch_free_crypto_news
    with runtime_config.historical_mode():
        with pytest.raises(RuntimeError):
            fetch_free_crypto_news(["BTC"], limit=1)


def test_pit_event_store_filters_by_available_at(tmp_path):
    from pit_event_store import PITEventStore
    from news_analyzer import fetch_pit_news
    p = tmp_path / "news.json"
    PITEventStore(p).write([
        {"title": "old", "published_at": "2025-01-01T09:00:00Z", "available_at": "2025-01-01T09:30:00Z", "source": "A", "assets": ["BTC"]},
        {"title": "late", "published_at": "2025-01-01T09:00:00Z", "available_at": "2025-01-01T12:00:00Z", "source": "B", "assets": ["BTC"]},
    ])
    out = fetch_pit_news("2025-01-01T10:00:00Z", assets=["BTC"], path=p)
    assert out["title"].tolist() == ["old"]


def test_registry_schema_hash_compatibility():
    from model_registry import verify_champion_artifacts
    meta = {"horizon": 7, "feature_cols": ["a", "b"], "feature_schema_hash": __import__("hashlib").sha256(b"a|b").hexdigest()[:32]}
    assert "feature_schema_mismatch" not in verify_champion_artifacts(meta, symbol="X", horizon=7, require=False)


def test_synthetic_audit_uses_untouched_final_context_slice():
    from evolutionary_learner import five_year_synthetic_audit
    out = five_year_synthetic_audit(years=2)
    assert out["learned_evaluation_set"] == "untouched_final_context_slice"


def test_oos_execution_metrics_reported():
    from probability_scorer import _oos_execution_metrics
    final = pd.DataFrame({"future_return": [0.02, -0.01, 0.03, -0.02, 0.0]})
    out = _oos_execution_metrics(final, np.array([0.9, 0.2, 0.8, 0.1, 0.4]), np.array([0.1, 0.8, 0.1, 0.9, 0.4]), 0.001)
    assert out["status"] == "ok"
    assert out["trades"] == 4
    assert "max_drawdown_pct" in out
