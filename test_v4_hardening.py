import os
import json
import numpy as np
import pandas as pd


def _hourly_df(n=320, seed=42):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0002, 0.008, n)))
    return pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC"),
        "open": close,
        "high": close * 1.008,
        "low": close * 0.992,
        "close": close,
        "volume": rng.integers(1000, 10000, n),
    })


def test_horizon_days_convert_to_bars_without_ambiguity():
    from horizon import HorizonSpec
    h = HorizonSpec.from_days(5, 60)
    assert h.candles == 120
    assert h.duration.total_seconds() == 5 * 86400


def test_probability_has_direction_and_profitability_separated():
    from probability_scorer import fit_live_calibrated
    meta = fit_live_calibrated(_hourly_df(), horizon=24, min_final_test=40)
    assert 0 <= meta["probability_up"] <= 1
    assert "probability_profitable" in meta
    assert "expected_net_return_pct" in meta
    assert meta["horizon"] == 24


def test_decision_exposes_net_edge_and_trade_quality():
    from decision_engine import make_final_decision
    class R:
        symbol = "X"
        final_score = 0.8
        recommendation = "تمایل به خرید"
        time_horizon = "کوتاه‌مدت"
        data_quality = 0.95
        probability_up = 0.75
        metadata = {"probability_model": {
            "fitted": True, "calibrated": True, "oos_samples": 120,
            "drift": {"status": "ok"}, "method": "test",
            "probability_profitable": 0.72, "expected_net_return_pct": 0.8,
        }}
    d = make_final_decision(R(), {"recommendation": "BUY", "confidence_pct": 70, "horizon": "SHORT"})
    assert d.decision_id
    assert d.trade_quality_score > 0
    assert d.expected_net_return_pct == 0.8
    assert d.probability_profitable_pct == 72.0


def test_regime_detector_returns_known_state():
    from regime_engine import detect_regime
    out = detect_regime(_hourly_df())
    assert out["label"] in {"unknown", "trend_up", "trend_down", "sideways", "transition", "high_volatility"}
    assert 0 <= out["confidence"] <= 1


def test_journal_horizon_uses_timeframe(tmp_path, monkeypatch):
    import trade_journal as tj
    state = tmp_path / "journal.json"
    monkeypatch.setattr(tj, "JOURNAL_PATH", state)
    class R:
        symbol = "BTC"
        final_score = 0.7
        recommendation = "خرید"
        probability_up = 0.7
        data_quality = 0.9
        factors = []
        time_horizon = "کوتاه‌مدت"
        metadata = {"probability_model": {"horizon_spec": {"timeframe_minutes": 60}}}
    eid = tj.record_analysis(R(), 100.0, horizon_days=5, timeframe_minutes=60)
    entries = json.loads(state.read_text())
    e = next(x for x in entries if x["id"] == eid)
    assert e["horizon_spec"]["candles"] == 120
    assert e["horizon_spec"]["duration_seconds"] == 5 * 86400


def test_unified_crypto_signal_provider_end_to_end(monkeypatch):
    import unified_signal_provider as usp
    df = _hourly_df(340, seed=99)
    monkeypatch.setattr(usp, "fetch_nobitex_dual_watchlist", lambda: {
        "BTCUSDT": df, "BTCIRT": df.assign(close=df.close * 60000, open=df.open * 60000, high=df.high * 60000, low=df.low * 60000),
        "ETHUSDT": df, "ETHIRT": df.assign(close=df.close * 3000, open=df.open * 3000, high=df.high * 3000, low=df.low * 3000),
        "USDTIRT": df.assign(close=np.full(len(df), 60000.0), open=np.full(len(df), 60000.0), high=np.full(len(df), 60000.0), low=np.full(len(df), 60000.0)),
    })
    provider = usp.UnifiedCryptoSignalProvider("BTC/USDT", use_ai=False, horizon_days=2)
    out = provider(df)
    assert "signal" in out.columns
    assert out["signal"].iloc[-1] in (-1, 0, 1)
    assert provider.last_decision is not None
    assert provider.last_decision.decision_id



def test_unified_provider_cross_feature_alignment_handles_mixed_timestamp_units():
    import unified_signal_provider as usp

    provider = usp.UnifiedCryptoSignalProvider("BTC/USDT")
    price_df = _hourly_df(80, seed=101)
    cross_df = _hourly_df(80, seed=102)
    price_df["date"] = price_df["date"].astype("datetime64[us, UTC]")
    cross_df["date"] = cross_df["date"].astype("datetime64[ns, UTC]")

    aligned = provider._align_cross_features(price_df, cross_df)

    assert len(aligned) == len(price_df)
    assert str(aligned["date"].dtype) == "datetime64[ns, UTC]"
