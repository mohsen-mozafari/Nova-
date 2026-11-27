import json
from pathlib import Path
import pandas as pd


def _df(n=220, seed=42):
    from data_fetcher import generate_synthetic_data
    return generate_synthetic_data(n=n, seed=seed, start_price=1000)


def test_factor_score_is_part_of_final_arbiter():
    from decision_engine import make_final_decision
    class R: pass
    def rep(prob, factor):
        r=R(); r.symbol="X"; r.final_score=factor; r.probability_up=prob; r.data_quality=.99; r.time_horizon="MEDIUM"
        r.factors=[]; r.metadata={"probability_model":{"fitted":True,"calibrated":True,"oos_samples":120,"edge_vs_baseline":.05,"oos_brier":.20,"drift":{"status":"ok"},"probability_long_profitable":.8,"probability_short_profitable":.8,"expected_long_net_return_pct":1.0,"expected_short_net_return_pct":1.0}}
        return r
    a=make_final_decision(rep(.60, .95), {})
    b=make_final_decision(rep(.60, -.95), {})
    assert a.ensemble_directional_score > b.ensemble_directional_score


def test_ai_confidence_is_not_probability():
    from decision_engine import _ai_recommendation_to_score
    assert 0 < _ai_recommendation_to_score("BUY", 10) < _ai_recommendation_to_score("BUY", 100)
    assert _ai_recommendation_to_score("BUY", 90) < 1.0
    assert -1.0 < _ai_recommendation_to_score("SELL", 10) < 0.0


def test_multi_horizon_builds_separate_models():
    from multi_horizon import fit_all_horizons
    meta=fit_all_horizons(_df(240))
    assert meta["horizon_count"] >= 2
    assert "horizon_models" in meta
    assert all(v["horizon_code"] in {"SHORT","MEDIUM","LONG"} for v in meta["horizon_models"].values())


def test_cross_features_reach_probability_model():
    from probability_scorer import fit_live_calibrated
    df=_df(220)
    extras=pd.DataFrame({"btc_local_premium_pct": [0.1]*len(df), "usdt_irt": [60000]*len(df)})
    meta=fit_live_calibrated(df, horizon=5, min_final_test=40, extra_features=extras)
    assert "btc_local_premium_pct" in meta["feature_cols"]
    assert "usdt_irt" in meta["feature_cols"]


def test_source_trust_rejects_low_sample_persisted_state(tmp_path, monkeypatch):
    import decision_engine
    path=tmp_path/"source_trust.json"
    path.write_text(json.dumps({"trust":{"bot":0.1,"ai":0.9},"samples":2,"calibrated":True}), encoding="utf-8")
    monkeypatch.setattr(decision_engine, "TRUST_PATH", path)
    t=decision_engine.load_source_trust()
    assert t["bot"] == .75 and t["ai"] == .25


def test_pit_store_never_returns_future_events(tmp_path, monkeypatch):
    import point_in_time_store as pit
    monkeypatch.setattr(pit, "PIT_DATA_DIR", tmp_path)
    pit.append_event("news", {"title":"future"}, event_time="2026-08-18T10:00:00Z", ingestion_time="2026-08-18T10:01:00Z", source="test")
    pit.append_event("news", {"title":"past"}, event_time="2026-08-17T10:00:00Z", ingestion_time="2026-08-17T10:01:00Z", source="test")
    rows=pit.iter_asof("news", "2026-08-17T23:00:00Z")
    assert [r["payload"]["title"] for r in rows] == ["past"]
