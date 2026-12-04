from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
ANDROID_PYTHON = ROOT / "android" / "app" / "src" / "main" / "python"
if str(ANDROID_PYTHON) not in sys.path:
    sys.path.insert(0, str(ANDROID_PYTHON))


def _services():
    spec = importlib.util.spec_from_file_location(
        "nova_android_opportunity_services", ANDROID_PYTHON / "nova_services.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _report(*, status: str = "verified"):
    size = 100
    index = np.arange(size)
    close = 100.0 + 0.15 * index + 1.2 * np.sin(2.0 * np.pi * index / 15.0)
    frame = pd.DataFrame({
        "date": pd.date_range("2026-08-01", periods=size, freq="D", tz="UTC"),
        "high": close + 1.0,
        "low": close - 1.0,
        "close": close,
    })
    report = SimpleNamespace(
        symbol="BTC/Nobitex",
        data_quality=0.92,
        factors=[],
        metadata={
            "_ai_price_history": frame,
            "as_of": "2026-11-29T00:00:00Z",
            "analysis_horizon_days": 30,
            "price_quote": {
                "provider": "Nobitex",
                "timestamp_status": status,
                "age_seconds": 180,
                "unit": "تومان",
            },
            "data_sources": {"analysis_quote": "USDT"},
            "risk_context": {"risk_status": "normal"},
            "event_risk": {"score": 0.1},
        },
    )
    research = {
        "recommendation": "BUY",
        "chart_score": 0.55,
        "evidence_coverage": 0.80,
        "evidence_confidence_pct": 75.0,
        "limitations": [],
    }
    decision = {
        "decision_code": "WAIT",
        "risk_gate": "blocked:model:not_fitted",
        "volatility_context": "normal",
        "directional_factor_count": 4,
        "directional_factor_support_pct": 85.0,
        "predictive_factor_count": 1,
    }
    return report, research, decision


def test_strong_chart_can_become_a_ranked_watch_setup_without_bypassing_trade_gate():
    services = _services()
    report, research, decision = _report()
    setup = services._build_research_opportunity(
        report,
        research_signal=research,
        decision=decision,
        decision_gate={"status": "READY"},
        decision_code="WAIT",
    )

    assert setup["status"] == "WATCH_BREAKOUT"
    assert setup["eligible"] is True
    assert setup["trade_approved"] is False
    assert setup["is_probability"] is False
    assert setup["price_unit"] == "USDT"
    assert setup["entry_trigger"] > setup["reference_close"]
    assert setup["stop_loss"] < setup["entry_trigger"]
    assert setup["target_1"] > setup["entry_trigger"]
    assert setup["target_2"] > setup["target_1"]
    assert setup["risk_gate"] == "blocked:model:not_fitted"


def test_stale_or_unverified_quotes_never_create_a_watch_setup():
    services = _services()
    report, research, decision = _report(status="unverified")
    setup = services._build_research_opportunity(
        report,
        research_signal=research,
        decision=decision,
        decision_gate={"status": "READY"},
        decision_code="WAIT",
    )
    assert setup["status"] == "BLOCKED_DATA"
    assert setup["eligible"] is False
    assert setup["entry_trigger"] is None


def test_bearish_spot_research_never_creates_a_short_entry():
    services = _services()
    report, research, decision = _report()
    research["recommendation"] = "SELL"
    research["chart_score"] = -0.42
    setup = services._build_research_opportunity(
        report,
        research_signal=research,
        decision=decision,
        decision_gate={"status": "READY"},
        decision_code="WAIT",
    )
    assert setup["status"] == "BEARISH"
    assert setup["direction"] == "BEARISH"
    assert setup["eligible"] is False
    assert setup["entry_trigger"] is None


def test_opportunity_board_ranks_eligible_setups_above_non_candidates():
    services = _services()
    rows = [
        {"symbol": "ETH", "research_opportunity": {"eligible": False, "priority_score": 90.0, "status": "FORMING"}},
        {"symbol": "BTC", "research_opportunity": {"eligible": True, "priority_score": 42.0, "status": "WATCH_BREAKOUT"}},
        {"symbol": "GOLD", "research_opportunity": {"eligible": True, "priority_score": 61.0, "status": "WATCH_BREAKOUT"}},
    ]
    board = services._build_opportunity_board(rows)
    assert board["ranked_assets"][0]["symbol"] == "GOLD"
    assert board["ranked_assets"][1]["symbol"] == "BTC"
    assert board["candidate_count"] == 2
    assert board["score_is_probability"] is False


def test_synthetic_history_never_becomes_a_real_opportunity():
    services = _services()
    report, research, decision = _report()
    report.metadata["is_synthetic"] = True
    setup = services._build_research_opportunity(
        report,
        research_signal=research,
        decision=decision,
        decision_gate={"status": "READY"},
        decision_code="BUY",
    )
    assert setup["status"] == "DEMO_ONLY"
    assert setup["eligible"] is False
    assert setup["entry_trigger"] is None

def test_missing_price_quote_timestamp_cannot_produce_a_watch_setup():
    services = _services()
    report, research, decision = _report()
    report.metadata.pop("price_quote")

    setup = services._build_research_opportunity(
        report,
        research_signal=research,
        decision=decision,
        decision_gate={"status": "READY"},
        decision_code="WAIT",
    )

    assert setup["status"] == "BLOCKED_DATA"
    assert setup["eligible"] is False
    assert setup["entry_trigger"] is None


def test_missing_event_risk_assessment_is_not_assumed_safe():
    services = _services()
    report, research, decision = _report()
    report.metadata.pop("event_risk")

    setup = services._build_research_opportunity(
        report,
        research_signal=research,
        decision=decision,
        decision_gate={"status": "READY"},
        decision_code="WAIT",
    )

    assert setup["status"] == "RISK_BLOCKED"
    assert setup["eligible"] is False
    assert setup["entry_trigger"] is None


def test_unknown_volatility_context_cannot_create_a_watch_setup():
    services = _services()
    report, research, decision = _report()
    decision["volatility_context"] = "unknown"
    report.metadata.pop("risk_context")

    setup = services._build_research_opportunity(
        report,
        research_signal=research,
        decision=decision,
        decision_gate={"status": "READY"},
        decision_code="WAIT",
    )

    assert setup["status"] == "RISK_BLOCKED"
    assert setup["eligible"] is False


def test_non_finite_data_quality_cannot_be_treated_as_high_quality():
    services = _services()
    report, research, decision = _report()
    report.data_quality = float("nan")

    setup = services._build_research_opportunity(
        report,
        research_signal=research,
        decision=decision,
        decision_gate={"status": "READY"},
        decision_code="WAIT",
    )

    assert setup["status"] == "BLOCKED_DATA"
    assert setup["eligible"] is False


def test_out_of_range_event_risk_score_is_fail_closed():
    services = _services()
    report, research, decision = _report()
    report.metadata["event_risk"]["score"] = -0.25

    setup = services._build_research_opportunity(
        report,
        research_signal=research,
        decision=decision,
        decision_gate={"status": "READY"},
        decision_code="WAIT",
    )

    assert setup["status"] == "RISK_BLOCKED"
    assert setup["eligible"] is False

def test_crypto_quote_older_than_six_hours_is_blocked():
    services = _services()
    report, research, decision = _report()
    report.metadata["price_quote"]["age_seconds"] = 8 * 3600

    setup = services._build_research_opportunity(
        report,
        research_signal=research,
        decision=decision,
        decision_gate={"status": "READY"},
        decision_code="WAIT",
    )

    assert setup["status"] == "BLOCKED_DATA"
    assert setup["eligible"] is False
    assert setup["entry_trigger"] is None


def test_iranian_etf_quote_uses_session_aware_seventy_two_hour_window():
    services = _services()
    report, research, decision = _report()
    report.symbol = "عیار (طلا)"
    report.metadata["price_quote"].update({
        "provider": "TSETMC",
        "age_seconds": 30 * 3600,
    })

    setup = services._build_research_opportunity(
        report,
        research_signal=research,
        decision=decision,
        decision_gate={"status": "READY"},
        decision_code="WAIT",
    )

    assert setup["status"] == "WATCH_BREAKOUT"
    assert setup["eligible"] is True
    assert setup["trade_approved"] is False
