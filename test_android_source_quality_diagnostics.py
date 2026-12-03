from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest


ROOT = Path(__file__).resolve().parent
ANDROID_PYTHON = ROOT / "android" / "app" / "src" / "main" / "python"
if str(ANDROID_PYTHON) in sys.path:
    sys.path.remove(str(ANDROID_PYTHON))
sys.path.insert(0, str(ANDROID_PYTHON))

_SPEC = importlib.util.spec_from_file_location(
    "nova_android_watchlist_quality_under_test",
    ANDROID_PYTHON / "watchlist_analysis.py",
)
assert _SPEC is not None and _SPEC.loader is not None
_ANDROID_WATCHLIST = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _ANDROID_WATCHLIST
_SPEC.loader.exec_module(_ANDROID_WATCHLIST)


def _ohlcv(timestamps: list[str]) -> pd.DataFrame:
    size = len(timestamps)
    return pd.DataFrame({
        "date": pd.to_datetime(timestamps, utc=True),
        "open": [100.0] * size,
        "high": [102.0] * size,
        "low": [98.0] * size,
        "close": [101.0] * size,
        "volume": [1000.0] * size,
    })


def test_source_quality_gate_exposes_each_ohlcv_component_and_future_blocker():
    reference = "2026-11-29T10:00:00+00:00"
    report = SimpleNamespace(data_quality=0.95, metadata={"as_of": reference})
    valid = _ohlcv([
        "2026-11-29T09:58:00Z",
        "2026-11-29T09:59:00Z",
        "2026-11-29T10:00:00Z",
    ])
    future = _ohlcv([
        "2026-11-29T10:01:30Z",
        "2026-11-29T10:02:00Z",
    ])

    _ANDROID_WATCHLIST._attach_source_quality(
        report, market="tse", fund_history=valid, macro_history=future
    )

    quality = report.metadata["source_quality"]
    summary = report.metadata["source_quality_summary"]
    gate = report.metadata["data_quality_gate"]

    assert quality["fund_history"]["quality_method"] == "ohlcv_quality_components"
    assert quality["fund_history"]["ohlcv_quality"]["sample_size"] == 3
    assert quality["fund_history"]["ohlcv_quality"]["score"] > 0.9
    assert quality["macro_history"]["timestamp_status"] == "future_dated"
    assert quality["macro_history"]["quality"] == 0.0
    assert summary["reference_timestamp"] == reference
    assert summary["future_dated_sources"] == ["macro_history"]
    assert summary["low_quality_sources"] == ["macro_history"]
    assert summary["lowest_quality_source"] == "macro_history"
    assert gate["minimum_required"] == 0.70
    assert gate["passed"] is False
    assert gate["blocking_sources"] == ["macro_history"]
    assert report.data_quality == 0.5


def test_source_quality_gate_reports_empty_sources_without_hiding_them():
    report = SimpleNamespace(
        data_quality=0.9,
        metadata={"as_of": "2026-11-29T10:00:00+00:00"},
    )
    empty = pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])

    _ANDROID_WATCHLIST._attach_source_quality(report, market="tse", empty_fund=empty)

    assert report.metadata["source_quality"]["empty_fund"]["error"] == "empty_source"
    assert report.metadata["source_quality_summary"]["empty_sources"] == ["empty_fund"]
    assert report.metadata["data_quality_gate"]["passed"] is False
    assert report.metadata["data_quality_gate"]["blocking_sources"] == ["empty_fund"]



def _history_with_trade_times(trade_times: list[str], candle_times: list[str] | None = None):
    dates = candle_times or ["2026-11-28T00:00:00Z"] * len(trade_times)
    return pd.DataFrame({
        "date": pd.to_datetime(dates, utc=True),
        "last_trade_at": trade_times,
    })


def test_fund_analysis_reference_uses_verified_fresh_live_tsetmc_trade():
    now = pd.Timestamp("2026-11-29T10:40:00Z")
    history = _history_with_trade_times(["2026-11-28T12:00:00Z"])
    quote = {
        "timestamp_status": "verified",
        "is_live_quote": True,
        "last_trade_at": "2026-11-29T10:39:30Z",
    }

    reference, source = _ANDROID_WATCHLIST._fund_analysis_reference(
        history, quote, now=now
    )

    assert reference == pd.Timestamp("2026-11-29T10:39:30Z")
    assert source == "verified_tsetmc_trade_quote"


def test_fund_analysis_reference_ignores_unverified_live_looking_quote():
    now = pd.Timestamp("2026-11-29T10:40:00Z")
    history = _history_with_trade_times(
        ["2026-11-29T09:30:00Z", "2026-11-29T08:45:00Z"],
        ["2026-11-28T00:00:00Z", "2026-11-27T00:00:00Z"],
    )
    quote = {
        "timestamp_status": "unverified",
        "is_live_quote": False,
        "last_trade_at": "2026-11-29T10:35:00Z",
    }

    reference, source = _ANDROID_WATCHLIST._fund_analysis_reference(
        history, quote, now=now
    )

    assert reference == pd.Timestamp("2026-11-29T09:30:00Z")
    assert source == "historical_tsetmc_trade_history"


def test_fund_analysis_reference_rejects_future_quote_beyond_tolerance():
    now = pd.Timestamp("2026-11-29T10:40:00Z")
    history = _history_with_trade_times(["2026-11-29T09:15:00Z"])
    quote = {
        "timestamp_status": "verified",
        "is_live_quote": True,
        "last_trade_at": "2026-11-29T10:41:30Z",
    }

    reference, source = _ANDROID_WATCHLIST._fund_analysis_reference(
        history, quote, now=now
    )

    assert reference == pd.Timestamp("2026-11-29T09:15:00Z")
    assert source == "historical_tsetmc_trade_history"


def test_fund_analysis_reference_caps_small_future_clock_skew_at_now():
    now = pd.Timestamp("2026-11-29T10:40:00Z")
    history = _history_with_trade_times(["2026-11-28T12:00:00Z"])
    quote = {
        "timestamp_status": "within_clock_skew_tolerance",
        "is_live_quote": True,
        "last_trade_at": "2026-11-29T10:40:30Z",
    }

    reference, source = _ANDROID_WATCHLIST._fund_analysis_reference(
        history, quote, now=now
    )

    assert reference == now
    assert source == "verified_tsetmc_trade_quote"


def test_fund_analysis_reference_uses_maximum_valid_date_not_last_row():
    now = pd.Timestamp("2026-11-29T10:40:00Z")
    history = pd.DataFrame({
        "date": pd.to_datetime([
            "2026-11-27T00:00:00Z",
            "2026-11-28T00:00:00Z",
            "2026-11-26T00:00:00Z",
        ], utc=True)
    })

    reference, source = _ANDROID_WATCHLIST._fund_analysis_reference(
        history, None, now=now
    )

    assert reference == pd.Timestamp("2026-11-28T00:00:00Z")
    assert source == "historical_candle_fallback"

def test_source_quality_scores_pit_rows_and_excludes_future_tail():
    reference = "2026-11-29T10:00:00+00:00"
    report = SimpleNamespace(data_quality=0.95, metadata={"as_of": reference})
    mixed = _ohlcv([
        "2026-11-29T09:58:00Z",
        "2026-11-29T09:59:00Z",
        "2026-11-29T10:00:00Z",
        "2026-11-29T10:01:30Z",
        "2026-11-29T10:02:00Z",
    ])

    _ANDROID_WATCHLIST._attach_source_quality(
        report, market="tse", macro_history=mixed
    )

    item = report.metadata["source_quality"]["macro_history"]
    summary = report.metadata["source_quality_summary"]
    assert item["timestamp_status"] == "future_rows_excluded"
    assert item["future_rows_rejected"] == 2
    assert item["ohlcv_quality"]["sample_size"] == 3
    assert item["last_timestamp"] == reference
    assert item["quality"] > 0.90
    assert summary["future_dated_sources"] == []
    assert summary["future_rows_excluded_sources"] == ["macro_history"]
    assert report.metadata["data_quality_gate"]["passed"] is True


@pytest.mark.parametrize("target", ["android", "desktop"])
def test_gold_silver_factors_never_receive_rows_after_analysis_as_of(target, monkeypatch):
    factor_path = (
        ANDROID_PYTHON / "multi_factor.py"
        if target == "android"
        else ROOT / "multi_factor.py"
    )
    factor_spec = importlib.util.spec_from_file_location(
        f"nova_{target}_multifactor_pit_under_test",
        factor_path,
    )
    assert factor_spec is not None and factor_spec.loader is not None
    engine = importlib.util.module_from_spec(factor_spec)
    sys.modules[factor_spec.name] = engine
    factor_spec.loader.exec_module(engine)

    reference = "2026-11-29T10:00:00+00:00"
    captured = {}

    def record(name):
        def _capture(frame, *args, **kwargs):
            captured.setdefault(name, []).append(
                pd.to_datetime(frame["date"], utc=True).copy()
            )
            return engine.FactorResult(name, 0.0, 1.0, "test capture", {"quality": 1.0})
        return _capture

    monkeypatch.setattr(engine, "technical_factor", record("fund"))
    monkeypatch.setattr(engine, "trend_structure_factor", record("fund"))
    monkeypatch.setattr(engine, "volume_confirmation_factor", record("fund"))
    monkeypatch.setattr(engine, "volatility_context_factor", record("fund"))
    monkeypatch.setattr(engine, "momentum_factor", record("momentum"))
    monkeypatch.setattr(engine, "relative_strength_factor", lambda fund, global_, *a, **k: (
        captured.setdefault("relative_strength", []).extend([
            pd.to_datetime(fund["date"], utc=True).copy(),
            pd.to_datetime(global_["date"], utc=True).copy(),
        ]) or engine.FactorResult("relative", 0.0, 1.0, "test capture", {"quality": 1.0})
    ))
    monkeypatch.setattr(engine, "inverse_momentum_factor", record("usd_index"))
    monkeypatch.setattr(engine, "rial_devaluation_factor", record("usdt_irt"))
    monkeypatch.setattr(engine, "detect_regime", lambda frame: (
        captured.setdefault("regime", []).append(pd.to_datetime(frame["date"], utc=True).copy())
        or {"label": "test_regime"}
    ))
    monkeypatch.setattr(engine.AnalysisReport, "finalize", lambda self: self)

    frames = {
        name: _ohlcv([
            "2026-11-29T09:58:00Z",
            "2026-11-29T10:00:00Z",
            "2026-11-29T10:01:30Z",
        ])
        for name in ("fund", "global", "usd", "fx", "usd_free")
    }

    report = engine.analyze_gold_silver_fund(
        "test fund",
        frames["fund"],
        frames["global"],
        frames["usd"],
        frames["fx"],
        False,
        as_of=reference,
        horizon_days=30,
        usd_free_market_df=frames["usd_free"],
    )

    cutoff = pd.Timestamp(reference)
    assert captured, "Expected the analysis factors to be invoked."
    for factor_name, series_list in captured.items():
        for series in series_list:
            assert len(series) == 2, f"{factor_name} received unfiltered rows: {series.tolist()}"
            assert series.max() <= cutoff, f"{factor_name} received post-cutoff data."
    diagnostics = report.metadata["point_in_time_filter"]
    assert diagnostics["fund"]["future_rows_rejected"] == 1
    assert diagnostics["global_metal"]["future_rows_rejected"] == 1
    assert diagnostics["usd_index"]["future_rows_rejected"] == 1
    assert diagnostics["usdt_irt"]["future_rows_rejected"] == 1
    assert diagnostics["usd_free_market"]["future_rows_rejected"] == 1
