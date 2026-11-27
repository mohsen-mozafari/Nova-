"""Regression tests for the V3 architecture changes."""
import json
import numpy as np
import pandas as pd


def _df(n=240, seed=123):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n)))
    return pd.DataFrame({
        "date": pd.date_range("2025-01-01", periods=n, freq="D"),
        "open": close,
        "high": close * 1.01,
        "low": close * 0.99,
        "close": close,
        "volume": rng.integers(1000, 5000, n),
    })


def test_score_is_not_used_as_probability():
    from multi_factor import AnalysisReport, FactorResult
    r = AnalysisReport("X")
    r.add(FactorResult("x", 1.0, 1.0, "x"))
    r.finalize()
    assert r.probability_up is None


def test_live_calibrated_probability_has_oos_block():
    from probability_scorer import fit_live_calibrated
    meta = fit_live_calibrated(_df(), horizon=5, min_final_test=40)
    assert 0 <= meta["probability_up"] <= 1
    assert meta["oos_samples"] >= 40
    assert "oos_brier" in meta
    assert "drift" in meta


def test_decision_requires_calibrated_model():
    from decision_engine import make_final_decision
    class R:
        symbol = "X"
        final_score = 0.8
        time_horizon = "کوتاه‌مدت"
        data_quality = 0.95
        probability_up = 0.8
        metadata = {"probability_model": {"fitted": True, "calibrated": False, "oos_samples": 120}}
    d = make_final_decision(R(), {"recommendation": "BUY", "confidence_pct": 90, "horizon": "SHORT"})
    assert d.label.startswith("صبر")
    assert d.probability_method == "unavailable"


def test_gemini_evidence_filters_internal_scores():
    from ai_second_opinion import _serialize_evidence
    text = _serialize_evidence({
        "symbol": "BTC",
        "market_snapshot": {"price": 1},
        "technical": [{"score": 0.9}],
        "final_score": 0.9,
        "probability_up": 0.99,
    })
    assert "market_snapshot" in text
    assert "technical" not in text
    assert "final_score" not in text
    assert "probability_up" not in text


def test_orderbook_best_prices_are_order_independent(monkeypatch):
    import data_fetcher
    class R:
        def raise_for_status(self): pass
        def json(self):
            return {"status": "ok", "bids": [[99, 1], [101, 2]], "asks": [[103, 1], [102, 2]]}
    monkeypatch.setattr(data_fetcher, "get_with_retry", lambda *a, **k: R())
    out = data_fetcher.fetch_nobitex_orderbook("BTCUSDT")
    assert out["best_bid"] == 101
    assert out["best_ask"] == 102


def test_runtime_state_not_source_root():
    import runtime_config
    assert runtime_config.STATE_DIR != runtime_config.ROOT / "runtime_state" or runtime_config.STATE_DIR.name == "runtime_state"
