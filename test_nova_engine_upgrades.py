"""Regression checks for NOVA's expanded deterministic research factors and safety gates."""
from types import SimpleNamespace

import numpy as np
import pandas as pd

import decision_engine
from market_quality import evaluate_ohlcv_quality
from multi_factor import (
    trend_structure_factor,
    volume_confirmation_factor,
    volatility_context_factor,
)


def _frame(close, volume=None, dates=None):
    close = np.asarray(close, dtype=float)
    if volume is None:
        volume = np.full(len(close), 100.0)
    volume = np.asarray(volume, dtype=float)
    if dates is None:
        dates = pd.date_range("2026-01-01", periods=len(close), freq="h", tz="UTC")
    previous = np.r_[close[0], close[:-1]]
    return pd.DataFrame({
        "date": dates,
        "open": previous,
        "high": np.maximum(previous, close) * 1.002,
        "low": np.minimum(previous, close) * 0.998,
        "close": close,
        "volume": volume,
    })


def test_trend_structure_factor_changes_sign_with_trend():
    upward = _frame(np.linspace(100.0, 150.0, 120))
    downward = _frame(np.linspace(150.0, 100.0, 120))
    up = trend_structure_factor(upward)
    down = trend_structure_factor(downward)
    assert up.weight > 0 and up.score > 0.25
    assert down.weight > 0 and down.score < -0.25
    assert up.metadata["fast_ema"] > up.metadata["slow_ema"]
    assert down.metadata["fast_ema"] < down.metadata["slow_ema"]


def test_volume_confirmation_supports_direction_only_when_volume_expands():
    up_close = np.r_[np.linspace(100.0, 110.0, 80), 112.0]
    down_close = np.r_[np.linspace(100.0, 110.0, 80), 108.0]
    volume = np.r_[np.full(80, 100.0), 500.0]
    up = volume_confirmation_factor(_frame(up_close, volume))
    down = volume_confirmation_factor(_frame(down_close, volume))
    assert up.weight > 0 and up.score > 0.4
    assert down.weight > 0 and down.score < -0.4
    assert up.metadata["relative_volume"] == 5.0


def test_volume_confirmation_does_not_invent_a_signal_without_volume():
    frame = _frame(np.linspace(100.0, 120.0, 100), np.zeros(100))
    factor = volume_confirmation_factor(frame)
    assert factor.weight == 0
    assert factor.metadata["quality"] == 0


def test_volatility_context_flags_extreme_expansion_without_directional_vote():
    base = [0.001 + 0.0002 * np.sin(i * 0.7) for i in range(120)]
    shock = [0.04 if i % 2 == 0 else -0.035 for i in range(25)]
    close = 100.0 * np.cumprod(1.0 + np.asarray(base + shock))
    factor = volatility_context_factor(_frame(close))
    assert factor.weight == 0
    assert factor.metadata["risk_status"] == "extreme"
    assert factor.metadata["volatility_ratio"] >= 4.0


def test_duplicate_timestamps_reduce_market_timestamp_quality():
    clean = _frame(np.linspace(100.0, 110.0, 80))
    duplicate = pd.concat([clean, clean.iloc[[-1]]], ignore_index=True)
    q_clean = evaluate_ohlcv_quality(clean, max_age_hours=10000, market="unknown", as_of=clean["date"].iloc[-1])
    q_duplicate = evaluate_ohlcv_quality(duplicate, max_age_hours=10000, market="unknown", as_of=duplicate["date"].iloc[-1])
    assert q_duplicate.timestamp_quality < q_clean.timestamp_quality
    assert q_duplicate.score < q_clean.score


def test_extreme_volatility_forces_no_action_even_if_directional_score_is_positive(monkeypatch):
    monkeypatch.setattr(decision_engine, "_model_health_ok", lambda *args, **kwargs: (True, "test_ok"))
    monkeypatch.setattr(decision_engine, "_market_gate", lambda *args, **kwargs: (True, "test_ok"))
    monkeypatch.setattr(decision_engine, "_event_gate", lambda *args, **kwargs: {"score": 0.0, "level": "normal"})
    monkeypatch.setattr(decision_engine, "_profit_health_ok", lambda *args, **kwargs: (True, "test_ok"))
    monkeypatch.setattr(
        decision_engine, "load_source_trust",
        lambda **kwargs: {"bot": 0.75, "ai": 0.25, "samples": 0, "calibrated": False},
    )
    report = SimpleNamespace(
        symbol="BTC/Nobitex",
        final_score=0.8,
        probability_up=0.75,
        data_quality=0.95,
        time_horizon="SHORT",
        factors=[],
        metadata={
            "probability_model": {},
            "regime": {"confidence": 0.8},
            "risk_context": {"risk_status": "extreme", "volatility_ratio": 4.6},
        },
    )
    decision = decision_engine.make_final_decision(report, {})
    assert decision.risk_gate == "blocked:extreme_volatility"
    assert decision.action_type == "NO_ACTION"
    assert decision.label == "صبر کن / کاری نکن"
