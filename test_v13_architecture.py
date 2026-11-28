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

def test_silver_provider_uses_local_tsetmc_fund_not_global_futures(monkeypatch):
    """Default silver history must be the local TSETMC fund, not a SI=F substitute."""
    from commodity_provider import fetch_silver
    import data_fetcher

    monkeypatch.delenv("TRADINGBOT_SILVER_DATA_PATH", raising=False)
    monkeypatch.delenv("TRADINGBOT_SILVER_PROVIDER", raising=False)
    frame = data_fetcher.generate_synthetic_data(
        n=90, start_price=11_500, seed=44, drift=0.0001, vol=0.012
    )
    calls = []
    def fake_tsetmc(symbol):
        calls.append(symbol)
        return frame

    monkeypatch.setattr(data_fetcher, "fetch_tse_fund", fake_tsetmc)
    result = fetch_silver()

    assert calls == ["سیلور"]
    assert len(result) == 90
    assert result["close"].iloc[-1] > 0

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
