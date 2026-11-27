import os
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest


def test_sell_is_not_short_by_default():
    from action_policy import semantics
    assert semantics("SELL").requires_existing_long
    assert not semantics("SELL").creates_short
    assert semantics("SHORT", allow_short=True).inventory_transition == "open_short"


def test_stable_hash_is_process_independent():
    from stable_hash import stable_int
    assert stable_int("BTCUSDT", 1000) == stable_int("BTCUSDT", 1000)
    assert stable_int("ETHUSDT", 1000) != stable_int("BTCUSDT", 1000)


def test_historical_pit_requires_explicit_times():
    from point_in_time_store import append_event
    from runtime_config import historical_mode
    with historical_mode():
        with pytest.raises(ValueError):
            append_event("x", {"a": 1})


def test_snapshot_hash_ignores_wall_clock():
    from decision_snapshot import build_snapshot
    a = build_snapshot(symbol="BTC", as_of="2026-08-18T00:00:00Z")
    b = dict(a)
    b["created_at"] = "2030-01-01T00:00:00Z"
    assert a["sha256"] == b["sha256"]


def test_orderbook_detects_sequence_gap_and_rebuilds():
    from orderbook_engine import LocalOrderBook
    ob = LocalOrderBook("BTCUSDT")
    ob.apply_snapshot([[100, 1]], [[101, 1]], sequence=10)
    assert ob.apply_delta([[100.5, 2]], [], sequence=11)
    assert not ob.apply_delta([], [], sequence=13)
    assert ob.resync_required
    ob.apply_snapshot([[99, 1]], [[100, 1]], sequence=20)
    assert not ob.resync_required
    assert ob.best_bid == 99


def test_fund_metrics_expose_premium_and_liquidity():
    from etf_fund_metrics import build_metrics
    m = build_metrics(market_price=110, nav=100, volume=1000000, spread_bps=20)
    assert abs(m["premium_discount_pct"] - 10) < 1e-9
    assert 0 <= m["liquidity_score"] <= 1


def test_baseline_tournament_returns_multiple_benchmarks():
    from data_fetcher import generate_synthetic_data
    from baseline_tournament import evaluate_baselines
    df = generate_synthetic_data(220, seed=123)
    out = evaluate_baselines(df, horizon=5, cost_bps=20)
    assert {"always_long", "always_flat", "momentum_3", "ma_10_30"} <= set(out)


def test_paired_champion_gate_requires_positive_ci():
    from champion_challenger import paired_improvement
    champ = np.zeros(60)
    chall = np.ones(60) * 0.01
    result = paired_improvement(champ, chall)
    assert result["eligible"] and result["promote"]


def test_macro_calendar_is_point_in_time():
    from macro_calendar import events_asof
    df = pd.DataFrame([
        {"event_time":"2026-08-17T12:00:00Z", "available_at":"2026-08-17T12:05:00Z", "event_name":"CPI"},
        {"event_time":"2026-08-18T12:00:00Z", "available_at":"2026-08-18T12:05:00Z", "event_name":"FOMC"},
    ])
    out = events_asof(df, "2026-08-17T13:00:00Z")
    assert list(out["event_name"]) == ["CPI"]
