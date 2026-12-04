from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

ROOT = Path(__file__).resolve().parent
ANDROID_PYTHON = ROOT / "android" / "app" / "src" / "main" / "python"
if str(ANDROID_PYTHON) in sys.path:
    sys.path.remove(str(ANDROID_PYTHON))
sys.path.insert(0, str(ANDROID_PYTHON))


def _android_module(name: str):
    alias = "_nova_decision_contract_" + name
    spec = importlib.util.spec_from_file_location(alias, ANDROID_PYTHON / (name + ".py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[alias] = module
    spec.loader.exec_module(module)
    return module


def test_unfitted_model_can_use_strong_multifactor_direction_without_fake_probability(monkeypatch):
    runtime = _android_module("runtime_config")
    monkeypatch.setitem(sys.modules, "runtime_config", runtime)
    engine = _android_module("decision_engine")
    monkeypatch.setattr(engine, "load_source_trust", lambda **kwargs: {
        "bot": 0.75, "ai": 0.25, "samples": 0, "calibrated": False
    })
    monkeypatch.setattr(engine, "_market_gate", lambda report, mode: (True, "research"))
    factors = [
        SimpleNamespace(weight=1.0, score=0.80, metadata={"quality": 0.90, "predictive_signal": True}),
        SimpleNamespace(weight=0.8, score=0.72, metadata={"quality": 0.85}),
        SimpleNamespace(weight=0.7, score=0.65, metadata={"quality": 0.80}),
        SimpleNamespace(weight=0.6, score=0.60, metadata={"quality": 0.75}),
    ]
    report = SimpleNamespace(
        symbol="BTC/Nobitex", final_score=0.80, probability_up=None,
        data_quality=0.92, time_horizon="MEDIUM", factors=factors,
        metadata={
            "probability_model": {"fitted": False, "calibrated": False},
            "event_risk": {"score": 0.0},
            "risk_context": {"risk_status": "normal"},
            "regime": {"confidence": 0.9, "label": "trend"},
        },
    )
    result = engine.make_final_decision(report, {}, decision_mode="research")
    assert result.label == "خرید"
    assert result.risk_gate == "passed"
    assert result.model_health == "not_fitted"
    assert result.bot_score == 0.0
    assert result.decision_basis == "multi_factor_directional_evidence"
    assert result.directional_factor_count == 4
    assert result.directional_factor_support_pct == 100.0
    assert result.probability_up is None
    assert result.success_probability_pct is None
    assert result.probability_profitable_pct is None
    assert result.expected_net_return_pct is None

    report.metadata["final_decision"] = dict(result.__dict__)
    report.metadata["decision_gate"] = {"status": "READY", "reasons": []}
    payload = _android_module("nova_services")._serialize_report(report, 100.0, {})
    assert payload["decision_code"] == "BUY"
    assert payload["final_decision"]["decision_basis"] == "multi_factor_directional_evidence"
    assert payload["probability_up"] is None
    assert payload["final_decision"]["success_probability_pct"] is None


def test_unfitted_model_with_weak_factors_still_waits(monkeypatch):
    runtime = _android_module("runtime_config")
    monkeypatch.setitem(sys.modules, "runtime_config", runtime)
    engine = _android_module("decision_engine")
    monkeypatch.setattr(engine, "load_source_trust", lambda **kwargs: {
        "bot": 0.75, "ai": 0.25, "samples": 0, "calibrated": False
    })
    monkeypatch.setattr(engine, "_market_gate", lambda report, mode: (True, "research"))
    report = SimpleNamespace(
        symbol="ETH/Nobitex", final_score=0.28, probability_up=None,
        data_quality=0.92, time_horizon="MEDIUM",
        factors=[
            SimpleNamespace(weight=1.0, score=0.28, metadata={"quality": 0.90}),
            SimpleNamespace(weight=0.7, score=0.25, metadata={"quality": 0.80}),
        ],
        metadata={
            "probability_model": {"fitted": False, "calibrated": False},
            "event_risk": {"score": 0.0},
            "risk_context": {"risk_status": "normal"},
            "regime": {"confidence": 0.9, "label": "trend"},
        },
    )
    result = engine.make_final_decision(report, {}, decision_mode="research")
    assert result.label == "صبر کن / کاری نکن"
    assert result.risk_gate == "blocked:directional_evidence_insufficient"
    assert result.directional_factor_count == 2


def test_directional_fallback_keeps_market_and_event_hard_blocks(monkeypatch):
    runtime = _android_module("runtime_config")
    monkeypatch.setitem(sys.modules, "runtime_config", runtime)
    engine = _android_module("decision_engine")
    monkeypatch.setattr(engine, "load_source_trust", lambda **kwargs: {
        "bot": 0.75, "ai": 0.25, "samples": 0, "calibrated": False
    })
    rows = [
        SimpleNamespace(weight=1.0, score=0.80, metadata={"quality": 0.90}),
        SimpleNamespace(weight=0.8, score=0.72, metadata={"quality": 0.85}),
        SimpleNamespace(weight=0.7, score=0.65, metadata={"quality": 0.80}),
    ]
    report = SimpleNamespace(
        symbol="BTC/Nobitex", final_score=0.80, probability_up=None,
        data_quality=0.92, time_horizon="MEDIUM", factors=rows,
        metadata={
            "probability_model": {"fitted": False, "calibrated": False},
            "event_risk": {"score": 0.0},
            "risk_context": {"risk_status": "normal"},
            "regime": {"confidence": 0.9, "label": "trend"},
        },
    )
    monkeypatch.setattr(engine, "_market_gate", lambda report, mode: (False, "closed"))
    assert engine.make_final_decision(report, {}, decision_mode="research").risk_gate == "blocked:market:closed"
    monkeypatch.setattr(engine, "_market_gate", lambda report, mode: (True, "research"))
    report.metadata["event_risk"] = {"score": 0.9}
    assert engine.make_final_decision(report, {}, decision_mode="research").risk_gate == "blocked:event_risk"


def test_android_market_sources_includes_per_venue_session_state(monkeypatch):
    import json

    bridge = _android_module("android_bridge")
    fake_mobile = types.ModuleType("mobile_research")
    fake_mobile.market_sources_snapshot = lambda: {
        "generated_at": "2026-11-29T12:00:00Z", "quotes": [], "providers": []
    }
    fake_calendar = types.ModuleType("market_calendar")

    def session_state(market):
        return {
            "market": market,
            "is_open": market == "nobitex",
            "session": "OPEN_DAY" if market == "nobitex" else "CLOSED",
            "reason": "24x7" if market == "nobitex" else "iran_weekend_thu_fri",
            "timezone": "Asia/Tehran" if market != "nobitex" else "UTC",
            "hours_are_approximate": market != "nobitex",
        }

    fake_calendar.session_state = session_state
    monkeypatch.setitem(sys.modules, "mobile_research", fake_mobile)
    monkeypatch.setitem(sys.modules, "market_calendar", fake_calendar)
    monkeypatch.setattr(bridge, "_record_activity", lambda *args, **kwargs: None)

    payload = json.loads(bridge.market_sources_json())
    sessions = payload["result"]["market_sessions"]
    assert payload["ok"] is True
    assert set(sessions) == {"gold_fund", "silver_fund", "crypto"}
    assert sessions["gold_fund"]["reason"] == "iran_weekend_thu_fri"
    assert sessions["silver_fund"]["hours_are_approximate"] is True
    assert sessions["crypto"]["is_open"] is True

def test_probability_attachment_rejects_uncalibrated_outputs(monkeypatch):
    watchlist = _android_module("watchlist_analysis")
    fake_model = types.ModuleType("model_service")
    fake_model.train_all_horizons = lambda *args, **kwargs: {}
    fake_model.infer_all_horizons = lambda *args, **kwargs: {
        "selected_horizon": "MEDIUM",
        "horizon_models": {
            "MEDIUM": {
                "probability_up": 0.97,
                "fitted": True,
                "calibrated": False,
            }
        },
    }
    monkeypatch.setitem(sys.modules, "model_service", fake_model)
    report = SimpleNamespace(symbol="BTC/Nobitex", probability_up=0.97, metadata={})
    history = pd.DataFrame({"date": ["2026-11-29T10:00:00Z"]})

    watchlist._attach_probability(report, history, 30, research_fit=False)

    assert report.probability_up is None
    assert report.metadata["probability_model"]["probability_status"] == "uncalibrated"


def test_android_serializer_emits_only_risk_gated_decision_codes():
    services = _android_module("nova_services")
    report = SimpleNamespace(
        symbol="BTC/Nobitex",
        probability_up=0.72,
        factors=[],
        metadata={
            "probability_model": {
                "fitted": True, "calibrated": True, "probability_up": 0.72,
                "oos_samples": 200, "selection_auc": 0.65,
                "selection_brier_skill_score": 0.10, "selection_brier": 0.15,
                "live_drift": {"status": "low"},
            },
            "decision_gate": {"status": "READY", "reasons": []},
            "final_decision": {
                "risk_gate": "passed",
                "model_health": "ok",
                "action_type": "LONG_ENTRY",
                "label": "خرید",
            },
        },
    )

    payload = services._serialize_report(report, 1.0, {})

    assert payload["decision_code"] == "BUY"
    assert payload["final_decision"]["decision_code"] == "BUY"
    assert payload["probability_status"] == "calibrated"
    assert payload["probability_up"] == 0.72

    report.metadata["final_decision"]["model_health"] = "not_fitted"
    report.metadata["final_decision"]["risk_gate"] = "blocked:model:not_fitted"
    report.metadata["probability_model"]["calibrated"] = False
    fallback = services._serialize_report(report, 1.0, {})

    assert fallback["decision_code"] == "WAIT"
    assert fallback["probability_up"] is None
    assert fallback["probability_status"] == "uncalibrated"


def test_android_serializer_exposes_all_horizons_and_hides_invalid_probabilities():
    services = _android_module("nova_services")
    bad_horizon = {
        "fitted": True,
        "calibrated": True,
        "oos_samples": 12,
        "selection_auc": 0.70,
        "selection_brier_skill_score": 0.10,
        "selection_brier": 0.15,
        "probability_up": 0.97,
        "probability_long_profitable": 0.90,
        "profit_model_oos": {
            "long": {"oos_samples": 12, "calibrated": True, "oos_ece": 0.02}
        },
    }
    report = SimpleNamespace(
        symbol="ETH/Nobitex",
        probability_up=None,
        factors=[],
        metadata={
            "probability_model": {"fitted": False, "calibrated": False, "probability_status": "not_fitted"},
            "probability_models_by_horizon": {"SHORT": bad_horizon},
            "probability_horizon_errors": {"MEDIUM": "no champion model for ETH/MEDIUM"},
            "final_decision": {"risk_gate": "blocked:model:not_fitted", "model_health": "not_fitted"},
            "decision_gate": {"status": "READY", "reasons": []},
        },
    )
    payload = services._serialize_report(report, 1.0, {})
    model = payload["probability_model"]
    short = model["horizon_models"]["SHORT"]

    assert model["horizon_errors"]["MEDIUM"] == "no champion model for ETH/MEDIUM"
    assert short["probability_eligible"] is False
    assert short["probability_up"] is None
    assert short["profit_long_eligible"] is False
    assert short["probability_long_profitable"] is None
    assert payload["probability_model"]["horizon_models"]["SHORT"]["model_health_status"] == "insufficient_oos"


def test_approved_decision_preserves_action_type_through_android_serializer(monkeypatch):
    runtime = _android_module("runtime_config")
    monkeypatch.setitem(sys.modules, "runtime_config", runtime)
    engine = _android_module("decision_engine")
    monkeypatch.setattr(engine, "load_source_trust", lambda **kwargs: {
        "bot": 0.75, "ai": 0.25, "samples": 0, "calibrated": False
    })
    monkeypatch.setattr(engine, "_market_gate", lambda report, mode: (True, "research"))

    meta = {
        "fitted": True,
        "calibrated": True,
        "oos_samples": 200,
        "selection_auc": 0.65,
        "selection_brier_skill_score": 0.10,
        "selection_brier": 0.15,
        "live_drift": {"status": "low"},
        "decision_mode": "research",
        "horizon_code": "MEDIUM",
        "probability_long_profitable": 0.82,
        "expected_long_net_return_pct": 1.25,
        "profit_model_oos": {
            "long": {
                "oos_samples": 200,
                "calibrated": True,
                "oos_ece": 0.02,
                "oos_brier": 0.15,
            }
        },
    }
    report = SimpleNamespace(
        symbol="BTC/Nobitex",
        final_score=0.80,
        probability_up=0.95,
        data_quality=0.95,
        time_horizon="MEDIUM",
        factors=[SimpleNamespace(weight=1.0, score=0.80)],
        metadata={
            "probability_model": meta,
            "event_risk": {"score": 0.0, "level": "normal"},
            "risk_context": {"risk_status": "normal"},
            "regime": {"confidence": 0.9, "label": "trend"},
            "decision_mode": "research",
        },
    )

    decision = engine.make_final_decision(report, {}, decision_mode="research")

    assert decision.label == "خرید"
    assert decision.risk_gate == "passed"
    assert decision.model_health == "ok"
    assert decision.action_type == "LONG_ENTRY"

    report.metadata["final_decision"] = dict(decision.__dict__)
    report.metadata["decision_gate"] = {"status": "READY", "reasons": []}
    report.metadata["probability_model"] = dict(meta)
    services = _android_module("nova_services")
    payload = services._serialize_report(report, 100.0, {})

    assert payload["decision_code"] == "BUY"
    assert payload["final_decision"]["decision_code"] == "BUY"
    assert payload["final_decision"]["action_type"] == "LONG_ENTRY"
