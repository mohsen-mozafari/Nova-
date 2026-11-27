import pytest
import json
import pandas as pd
import numpy as np

def _df(n=360):
    rng=np.random.default_rng(7)
    close=100*np.exp(np.cumsum(rng.normal(0.0003,0.01,n)))
    return pd.DataFrame({"date":pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC"),"open":close,"high":close*1.01,"low":close*.99,"close":close,"volume":rng.integers(1000,10000,n)})

def _report():
    class R: pass
    r=R(); r.symbol="BTC"; r.final_score=-.8; r.time_horizon="کوتاه‌مدت"; r.data_quality=.95; r.probability_up=.25
    r.factors=[]; r.metadata={"probability_model":{"fitted":True,"calibrated":True,"oos_samples":120,"drift":{"status":"ok"},"method":"test","probability_long_profitable":.25,"probability_exit_profitable":.78, "probability_short_profitable":None,"expected_long_net_return_pct":-0.4,"expected_short_net_return_pct":0.9}}
    return r

def test_exit_success_uses_exit_profit_probability():
    from decision_engine import make_final_decision
    d=make_final_decision(_report(), {"recommendation":"SELL","confidence_pct":80,"horizon":"SHORT"})
    assert d.probability_exit_profitable_pct==78.0
    assert d.probability_long_profitable_pct==25.0
    assert d.success_probability_pct==78.0
    assert d.expected_net_return_pct is None
    assert d.expected_exit_net_return_pct is None

def test_event_risk_auto_derived_from_news_factor():
    from decision_engine import make_final_decision
    r=_report()
    class F: pass
    f=F(); f.metadata={"news":{"articles":[{"title":"FOMC rate decision shock","published_at":"2026-08-17T10:00:00Z"}]}}
    r.factors=[f]
    # low event risk still gets stored, but the current timestamp is runtime-dependent; just assert metadata is attached
    d=make_final_decision(r,{"recommendation":"SELL","confidence_pct":80,"horizon":"SHORT"})
    assert "event_risk" in r.metadata

def test_replay_rejects_future_news():
    from historical_replay import HistoricalReplayEngine
    eng=HistoricalReplayEngine(lambda s: None)
    bad={"timestamp":"2026-08-10T10:00:00Z","symbol":"BTC","news":[{"title":"future","published_at":"2026-08-11T00:00:00Z"}]}
    try: eng.run([bad]); assert False
    except ValueError as e: assert "leakage" in str(e)

def test_registry_uses_real_dataset_hash():
    from probability_scorer import fit_live_calibrated
    m=fit_live_calibrated(_df(), horizon=24, min_final_test=40)
    assert len(m["dataset_hash"])==32
    assert m["probability_exit_profitable"] is not None
    assert "calibration_diagnostics" in m
    assert m["calibration_diagnostics"]["n"] == m["oos_samples"]


def test_instrument_registry_forces_silver_to_commodity():
    from instrument_registry import resolve, provider_for
    spec = resolve("سیلور")
    assert spec.instrument_id == "SILVER_NOVA"
    assert provider_for("سیلور") == "commodity"


def test_historical_acquisition_rejects_silver_tse():
    from historical_data_engine import AcquisitionSpec, acquire
    import pytest
    with pytest.raises(ValueError, match="provider mismatch|Bourse-Kala"):
        acquire(AcquisitionSpec("tse", "سیلور", "2026-01-01", "2026-01-03", "1d"), output_dir="/tmp/nova-test-no-write")


def test_guard_rejects_training_in_production(monkeypatch):
    import model_service
    monkeypatch.setattr(model_service, "DECISION_MODE", "production")
    with pytest.raises(RuntimeError, match="forbidden in production"):
        model_service.guard_live_training("train")


def test_backtester_reports_censored_trades_separately():
    import pandas as pd
    from backtester import Backtester
    from risk_manager import RiskConfig

    class HoldThenBuy:
        def generate_signals(self, df):
            x=df.copy(); x["signal"]=[0]*(len(x)-2)+[1,0]; return x

    dates=pd.date_range("2026-01-01", periods=40, freq="h", tz="UTC")
    df=pd.DataFrame({"date":dates,"open":100.0,"high":101.0,"low":99.0,"close":100.0,"volume":1000.0})
    result=Backtester(df, HoldThenBuy(), RiskConfig(account_balance=100000), symbol="BTCUSDT").run()
    assert "censored_end_of_data_trades" in result
    assert "realized_trades" in result
    assert result["censored_end_of_data_trades"] >= 0


def test_news_rate_cut_and_hike_have_opposite_gold_impact():
    from news_intelligence import aggregate
    cut=aggregate([{"title":"Fed cuts rates by 25 bps","source":"A","published_at":"2026-08-18T10:00:00Z"}])
    hike=aggregate([{"title":"Fed hikes rates by 25 bps","source":"A","published_at":"2026-08-18T10:00:00Z"}])
    assert cut["clusters"][0]["rate_policy_direction"] == 1
    assert hike["clusters"][0]["rate_policy_direction"] == -1
    assert cut["asset_impact"]["GOLD"] > 0
    assert hike["asset_impact"]["GOLD"] < 0


def test_news_ambiguous_rates_do_not_apply_hike_prior():
    from news_intelligence import aggregate
    out=aggregate([{"title":"Fed keeps rates unchanged","source":"A","published_at":"2026-08-18T10:00:00Z"}])
    assert out["clusters"][0]["rate_policy_direction"] == 0
    assert out["clusters"][0]["asset_impact"]["GOLD"] == 0


def test_required_asset_validator_is_fail_closed():
    from watchlist_analysis import validate_required_assets
    r=type("R",(),{"symbol":"عیار (طلا)"})()
    out=validate_required_assets([(r,1.0),(type("R",(),{"symbol":"BTC/Nobitex"})(),2.0),(type("R",(),{"symbol":"ETH/Nobitex"})(),3.0)])
    assert out["ok"] is False and "سیلور" in out["missing"]


def test_calibration_diagnostics_reports_shape_and_metrics():
    from research_validation import calibration_diagnostics
    y=np.array([0,0,1,1]*30)
    p=np.array([.2,.3,.7,.8]*30)
    out=calibration_diagnostics(y,p,n_bootstrap=50)
    assert out["n"] == 120
    assert 0 <= out["ece"] <= 1
    assert out["mce"] >= 0
    assert out["ece_ci_low"] <= out["ece_ci_high"]


def test_snapshot_save_refuses_same_path_with_different_content():
    from decision_snapshot import build_snapshot, save_snapshot
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        first=build_snapshot(symbol="BTC",as_of="2026-08-18T00:00:00Z",market={"p":1})
        path=save_snapshot(first,d)
        second=dict(first); second["market"]={"p":2}
        second["sha256"]=first["sha256"]
        with pytest.raises(RuntimeError, match="overwrite|collision"):
            save_snapshot(second,d)


def test_model_registry_reloads_exit_profit_artifact(tmp_path, monkeypatch):
    import json
    import hashlib
    import joblib
    import numpy as np
    import pandas as pd
    from sklearn.linear_model import LogisticRegression
    import model_registry as mr

    monkeypatch.setattr(mr, "MODEL_REGISTRY_DIR", tmp_path)
    artifact_dir=tmp_path/"artifacts"; artifact_dir.mkdir()
    X=np.array([[0.0],[1.0],[2.0],[3.0]])
    y=np.array([0,0,1,1])
    models={}
    for name in ("direction","long_profit","exit_profit"):
        model=LogisticRegression().fit(pd.DataFrame(X, columns=["x"]),y); models[name]=model
    # Give exit a distinct prior so the assertion proves the correct artifact was used.
    models["exit_profit"].intercept_ = np.array([0.2])
    paths={}; hashes={}
    for name,obj in models.items():
        path=artifact_dir/f"{name}.joblib"; joblib.dump(obj,path); paths[name]=str(path.relative_to(tmp_path))
        hashes[name]=hashlib.sha256(path.read_bytes()).hexdigest()

    manifest={
        "champion_version":"v1",
        "model":{"feature_cols":["x"],"calibrated":True,"probability_long_profitable":.6},
        "artifacts":paths,"artifact_sha256":hashes,
    }
    (tmp_path/"BTC_h5_champion.json").write_text(json.dumps(manifest),encoding="utf-8")
    df=pd.DataFrame({"date":pd.date_range("2026-01-01",periods=20),"x":np.linspace(0,1,20),
                     "close":np.linspace(100,120,20),"open":np.linspace(100,120,20),
                     "high":np.linspace(101,121,20),"low":np.linspace(99,119,20),"volume":1000})
    out=mr.score_champion_latest("BTC",5,df)
    assert out is not None
    assert out["probability_exit_profitable"] is not None
    assert out["probability_short_profitable"] is None
    assert out["probability_exit_profitable"] != out["probability_long_profitable"]


def test_multi_horizon_builds_exit_consensus_without_short_fallback(monkeypatch):
    import multi_horizon as mh
    from horizon import HorizonSpec
    specs=(mh.HorizonModelSpec("SHORT",2),mh.HorizonModelSpec("MEDIUM",7),mh.HorizonModelSpec("LONG",30))
    def fake_fit(*args, **kwargs):
        h=kwargs["horizon"]
        code={2:"SHORT",7:"MEDIUM",30:"LONG"}.get(h,"MEDIUM")
        return {"fitted":True,"calibrated":True,"probability_up":.6,"probability_long_profitable":.7,
                "probability_exit_profitable":.8,"probability_short_profitable":None,"oos_samples":120,
                "edge_vs_baseline":.05,"oos_brier":.18,"drift":{"status":"ok"},"oos_accuracy":.65,
                "selection_edge_vs_baseline":.05,"selection_brier":.18,"selection_accuracy":.65,"selection_baseline_accuracy":.60,
                "selection_auc":.65,"selection_brier_skill_score":.10,
                "horizon_code":code}
    monkeypatch.setattr(mh, "fit_live_calibrated", fake_fit)
    monkeypatch.setattr(mh, "MIN_MODEL_OOS_SAMPLES", 40)
    monkeypatch.setattr(mh, "MIN_MODEL_EDGE_VS_BASELINE", 0.0)
    monkeypatch.setattr(mh, "MAX_MODEL_BRIER", 0.25)
    df=pd.DataFrame({"date":pd.date_range("2025-01-01",periods=100,freq="D"),"close":np.arange(100)+100})
    out=mh.fit_all_horizons(df,specs=specs)
    assert np.isclose(out["cross_horizon_exit_profitable"], .8)
    assert out["cross_horizon_short_profitable"] is None
