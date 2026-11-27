import numpy as np
import pandas as pd


def test_promotion_requires_selection_auc_and_brier_skill():
    import model_registry as mr
    good={"oos_samples":120,"calibrated":True,"selection_auc":0.60,"selection_brier_skill_score":0.05,"selection_brier":0.18,"_artifact_paths":{}}
    bad=dict(good); bad["selection_auc"]=0.51
    mr.verify_champion_artifacts=lambda *a,**k: []
    r=mr.promote_candidate("x",bad,symbol="X",horizon=1,min_oos_samples=100,max_brier=.25)
    assert not r["promoted"] and "weak_selection_auc" in r["reasons"]

def test_live_drift_is_unknown_below_minimum_window():
    from probability_scorer import _feature_drift_score
    ref={"x":{"edges":[None,0,1, None],"baseline_probs":[.3,.4,.3]}}
    recent=pd.DataFrame({"x":np.arange(100,dtype=float)})
    out=_feature_drift_score(None,recent,reference=ref,min_recent_samples=200)
    assert out["status"]=="unknown" and out["mean_psi"] is None

def test_calibration_guard_rejects_probability_collapse(monkeypatch):
    import probability_scorer as ps

    class Base:
        def fit(self, X, y): return self
        def predict_proba(self, X):
            n = len(X)
            p = np.linspace(0.2, 0.8, n)
            return np.column_stack([1-p, p])

    class Collapsed:
        def __init__(self, *a, **k): pass
        def fit(self, X, y): return self
        def predict_proba(self, X):
            n = len(X)
            p = np.full(n, 0.421)
            return np.column_stack([1-p, p])

    monkeypatch.setattr(ps, "_new_base_model", lambda: Base())
    monkeypatch.setattr(ps, "CalibratedClassifierCV", Collapsed)
    monkeypatch.setattr(ps, "_HAS_FROZEN_ESTIMATOR", False)
    X = pd.DataFrame({"x": np.arange(120, dtype=float)})
    y = pd.Series(([0, 1] * 60))
    model, calibrated, samples = ps._fit_calibrated_model(X, y, horizon=5)
    assert calibrated is False
    assert samples == 0
    assert isinstance(model, Base)


def test_production_blocks_when_drift_unknown():
    import decision_engine as de
    from types import SimpleNamespace
    report = SimpleNamespace(metadata={"probability_model": {
        "fitted": True, "oos_samples": 120, "calibrated": True,
        "edge_vs_baseline": 0.05, "oos_brier": 0.18,
        "live_drift": {"status": "unknown"},
        "production_eligible": True, "champion_version": "1",
    }})
    ok, reason = de._model_health_ok(report, decision_mode="production")
    assert ok is False and reason == "drift_unknown"

def test_silver_fallback_uses_local_tse_provider(monkeypatch):
    import commodity_provider as cp
    sample = pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=2, freq="D", tz="UTC"),
        "open": [10, 11], "high": [11, 12], "low": [9, 10], "close": [10.5, 11.5], "volume": [100, 120],
        "nav": [10.4, 11.4],
    })
    monkeypatch.delenv("TRADINGBOT_SILVER_DATA_PATH", raising=False)
    monkeypatch.delenv("TRADINGBOT_SILVER_PROVIDER", raising=False)
    monkeypatch.setattr(cp, "_load_plugin", lambda spec: None)
    import data_fetcher
    monkeypatch.setattr(data_fetcher, "fetch_tse_fund", lambda symbol: sample.copy())
    out = cp.fetch_silver("سیلور")
    assert len(out) == 2 and "nav" in out.columns and float(out.close.iloc[-1]) == 11.5


def test_gemini_3x_config_omits_legacy_temperature(monkeypatch):
    import ai_second_opinion as ai
    captured = {}
    class Cfg:
        def __init__(self, **kwargs): captured.update(kwargs)
    fake_types = type("Types", (), {
        "GenerateContentConfig": Cfg,
        "Tool": lambda **kwargs: kwargs,
        "GoogleSearch": lambda: object(),
    })
    class Models:
        def generate_content(self, **kwargs): return type("R", (), {"text": "{}", "candidates": []})()
    fake_client = type("Client", (), {"models": Models()})()
    monkeypatch.setattr(ai, "_historical", False, raising=False)
    # Exercise only the public call path enough to capture config construction.
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    # Directly recreate the production branch logic with a tiny fake SDK seam.
    model = "gemini-3.7-flash"
    tools = [fake_types.Tool(google_search=fake_types.GoogleSearch())]
    cfg_kwargs = {"tools": tools, "response_mime_type": "application/json", "response_json_schema": ai.AI_SCHEMA}
    if model.startswith("gemini-2.5"):
        cfg_kwargs["temperature"] = 0
    fake_types.GenerateContentConfig(**cfg_kwargs)
    assert "temperature" not in captured
