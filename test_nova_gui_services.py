from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import nova_services


def test_safe_json_converts_numpy_and_pandas_values():
    value = {
        "n": np.int64(7),
        "f": np.float64(1.25),
        "bad": float("nan"),
        "when": pd.Timestamp("2026-01-01", tz="UTC"),
        "nested": {"_private": "omit", "items": (np.int32(2),)},
    }
    converted = nova_services._safe_json(value)
    assert converted["n"] == 7
    assert converted["f"] == 1.25
    assert converted["bad"] is None
    assert converted["when"].startswith("2026-01-01")
    assert "_private" not in converted["nested"]
    assert converted["nested"]["items"] == [2]


def test_load_journal_entries_validates_json_array(tmp_path, monkeypatch):
    import runtime_config

    path = tmp_path / "journal.json"
    monkeypatch.setattr(runtime_config, "JOURNAL_PATH", path)
    assert nova_services.load_journal_entries() == ([], None)
    path.write_text('[{"id":"a","symbol":"BTC"}, 3]', encoding="utf-8")
    rows, error = nova_services.load_journal_entries()
    assert error is None
    assert rows == [{"id": "a", "symbol": "BTC"}]
    path.write_text('{"not":"an array"}', encoding="utf-8")
    rows, error = nova_services.load_journal_entries()
    assert rows == []
    assert "قالب دفتر" in error


def test_run_watchlist_uses_existing_core_without_persisting_demo(monkeypatch):
    import watchlist_analysis

    factor = SimpleNamespace(name="trend", score=0.25, weight=1.0, detail="positive", metadata={})
    report = SimpleNamespace(
        symbol="BTC/Nobitex", factors=[factor], final_score=0.25,
        recommendation="demo-only", time_horizon="medium", probability_up=0.5,
        data_quality=1.0, regime="trend",
        metadata={"probability_model": {"fitted": False}, "_ai_price_history": pd.DataFrame({"date": ["2026-01-01"], "close": [10]})},
    )
    captured = {}

    def fake_analyze_watchlist(**kwargs):
        captured.update(kwargs)
        return [(report, 10.0)], {}

    monkeypatch.setattr(watchlist_analysis, "analyze_watchlist", fake_analyze_watchlist)
    result = nova_services.run_watchlist_analysis(synthetic=True, record_to_journal=False)
    assert captured["use_synthetic"] is True
    assert captured["record_to_journal"] is False
    assert captured["strict_required_assets"] is False
    assert result["is_synthetic"] is True
    assert result["assets"][0]["probability_up"] is None  # unfitted fallback is not displayed as 50%
    assert len(result["assets"][0]["history"]) == 1


def test_synthetic_analysis_cannot_be_written_to_real_journal():
    with pytest.raises(ValueError, match="آزمایشی"):
        nova_services.run_watchlist_analysis(synthetic=True, record_to_journal=True)


def test_manual_outcome_delegates_and_validates(monkeypatch):
    import trade_journal

    calls = []
    monkeypatch.setattr(trade_journal, "record_manual_outcome", lambda *a, **kw: calls.append((a, kw)))
    with pytest.raises(ValueError):
        nova_services.record_manual_outcome("abc")
    with pytest.raises(ValueError):
        nova_services.record_manual_outcome("abc", outcome_price=0)
    nova_services.record_manual_outcome("abc", outcome_return_pct=-2.5, feedback="manual review")
    assert calls[0][0] == ("abc",)
    assert calls[0][1]["outcome_return_pct"] == -2.5


def test_backtest_delegates_to_existing_bot_and_checks_risk(monkeypatch):
    import bot

    calls = []
    monkeypatch.setattr(bot, "run_backtest", lambda **kwargs: (calls.append(kwargs) or {"net_profit_pct": 1.0}, [{"pnl": 1.0}]))
    result = nova_services.run_backtest_job(synthetic=True, risk_pct=1.2)
    assert calls[0]["use_synthetic"] is True
    assert result["trade_count"] == 1
    assert result["results"]["net_profit_pct"] == 1.0
    with pytest.raises(ValueError):
        nova_services.run_backtest_job(risk_pct=6)


def test_readonly_health_check_calls_existing_probe(monkeypatch):
    import integration_health

    monkeypatch.setattr(integration_health, "run_live_smoke", lambda **kwargs: {"mode": "READ_ONLY_LIVE_SMOKE", "no_orders": True, "results": [], "counts": {"PASS": 0}})
    result = nova_services.run_readonly_health_check(include_gemini=False, timeout=3)
    assert result["no_orders"] is True
    assert result["mode"] == "READ_ONLY_LIVE_SMOKE"
