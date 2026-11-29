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


def test_unfitted_model_does_not_get_a_duplicate_factor_vote(monkeypatch):
    runtime = _android_module("runtime_config")
    monkeypatch.setitem(sys.modules, "runtime_config", runtime)
    engine = _android_module("decision_engine")
    monkeypatch.setattr(engine, "load_source_trust", lambda **kwargs: {
        "bot": 0.75, "ai": 0.25, "samples": 0, "calibrated": False
    })
    monkeypatch.setattr(engine, "_market_gate", lambda report, mode: (True, "research"))

    report = SimpleNamespace(
        symbol="BTC/Nobitex",
        final_score=0.80,
        probability_up=None,
        data_quality=0.92,
        time_horizon="MEDIUM",
        factors=[SimpleNamespace(weight=1.0, score=0.80)],
        metadata={
            "probability_model": {"fitted": False, "calibrated": False},
            "event_risk": {"score": 0.0},
            "risk_context": {"risk_status": "normal"},
            "regime": {"confidence": 0.9, "label": "trend"},
        },
    )

    result = engine.make_final_decision(report, {}, decision_mode="research")

    assert result.label == "صبر کن / کاری نکن"
    assert result.risk_gate == "blocked:model:not_fitted"
    assert result.model_health == "not_fitted"
    assert result.bot_score == 0.0
    assert result.factor_score == 0.80
    assert result.ensemble_directional_score == 0.80
    assert result.agreement == "partial"


def test_probability_attachment_rejects_uncalibrated_outputs(monkeypatch):
    watchlist = _android_module("watchlist_analysis")
    fake_model = types.ModuleType("model_service")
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
            "probability_model": {"fitted": True, "calibrated": True},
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
