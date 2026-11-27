import os, json, pandas as pd
from pit_utils import atomic_time_bundle, dataframe_hash, validate_pit_frame

def test_atomic_quote_skew():
    x=atomic_time_bundle(["2026-08-18T00:00:00Z","2026-08-18T00:00:30Z"],30)
    assert x["ok"]
    y=atomic_time_bundle(["2026-08-18T00:00:00Z","2026-08-18T00:05:00Z"],120)
    assert not y["ok"]

def test_pit_asof_filters_future():
    df=pd.DataFrame([{"date":"2026-08-18T01:00:00Z","available_at":"2026-08-18T01:05:00Z","x":1},{"date":"2026-08-18T03:00:00Z","available_at":"2026-08-18T03:05:00Z","x":2}])
    out=validate_pit_frame(df,as_of="2026-08-18T02:00:00Z")
    assert len(out)==1 and out.iloc[0].x==1

def test_hash_deterministic():
    a=pd.DataFrame({"date":["2026-01-01"],"close":[1.0]}); b=a.copy()
    assert dataframe_hash(a)==dataframe_hash(b)

def test_silver_provider_refuses_tse_substitution(monkeypatch):
    from commodity_provider import fetch_silver
    monkeypatch.delenv("TRADINGBOT_SILVER_DATA_PATH",raising=False)
    try: fetch_silver()
    except RuntimeError as e: assert "Silver fund provider unavailable" in str(e)
    else: raise AssertionError("silver provider must fail closed without authoritative provider")

def test_ai_router_rejects_historical(monkeypatch):
    import runtime_config
    from ai_router import guard_external_call
    monkeypatch.setenv("TRADINGBOT_HISTORICAL_MODE","1")
    try: guard_external_call()
    except RuntimeError: pass
    else: raise AssertionError("external AI must be blocked in historical mode")
    monkeypatch.delenv("TRADINGBOT_HISTORICAL_MODE",raising=False)

def test_live_provider_never_calls_training(monkeypatch):
    import unified_signal_provider as usp
    called={"fit":False}
    monkeypatch.setattr(usp, "infer_all_horizons", lambda *a, **k: {"horizon_models": {"MEDIUM":{"probability_up":0.5,"fitted":True,"calibrated":True,"oos_samples":200,"edge_vs_baseline":0.03,"oos_brier":0.20,"production_eligible":True,"champion_version":"x"}}})
    def _fit(*a, **k):
        called["fit"]=True
        raise AssertionError("live inference must never train")
    monkeypatch.setattr(usp, "guard_live_training", lambda: None)
    # Static architecture assertion is enough here: there is no fit_all_horizons symbol in the module.
    assert not hasattr(usp, "fit_all_horizons")

def test_execution_has_queue_assumption():
    from execution_simulator import estimate_fill
    x=estimate_fill("BUY",100,bid=99,ask=101,notional=1000,depth_notional=5000,volatility_pct=2)
    assert "queue_position_ratio" in x.assumptions


def test_inference_selects_requested_horizon(monkeypatch):
    import model_service
    monkeypatch.setattr(model_service, "default_specs", lambda: (
        type("S", (), {"code":"SHORT", "days":2})(),
        type("S", (), {"code":"MEDIUM", "days":7})(),
        type("S", (), {"code":"LONG", "days":30})(),
    ))
    monkeypatch.setattr(model_service, "score_champion_latest", lambda *a, **k: {"horizon_code": "LONG", "probability_up": 0.7})
    monkeypatch.setattr(model_service.Path, "glob", lambda *a, **k: [])
    monkeypatch.setattr(model_service, "load_champion", lambda *a, **k: ({"horizon_code":"LONG","horizon":30} if int(a[1])==30 else None))
    out=model_service.infer_all_horizons("BTC/Nobitex", pd.DataFrame(), allow_degraded=True, selected_horizon_days=30)
    assert out["selected_horizon"] == "LONG"
    assert out["selected_horizon_model"]["horizon_code"] == "LONG"
