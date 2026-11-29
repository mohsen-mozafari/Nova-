import json
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
import numpy as np


def test_validate_freshness_rejects_future_rows_and_requires_closed_proof():
    from data_integrity import validate_freshness
    as_of = pd.Timestamp("2026-09-04T12:00:00Z")
    df = pd.DataFrame({"date": ["2026-09-04T11:00:00Z", "2026-09-04T13:00:00Z"], "close": [1, 2]})
    out, meta = validate_freshness(df, as_of=as_of, max_age_seconds=7200, require_closed=True)
    assert out.empty
    assert meta["future_rows_rejected"] == 1
    assert meta["reason"] == "missing_closed_candle_proof"


def test_validate_freshness_rejects_future_even_when_closure_column_says_true():
    from data_integrity import validate_freshness
    as_of = pd.Timestamp("2026-09-04T12:00:00Z")
    df = pd.DataFrame({"date": ["2026-09-04T11:00:00Z", "2026-09-04T13:00:00Z"], "is_closed_candle": [True, True]})
    out, meta = validate_freshness(df, as_of=as_of, max_age_seconds=7200, require_closed=True)
    assert len(out) == 1 and out.iloc[0]["date"] == pd.Timestamp("2026-09-04T11:00:00Z")
    assert meta["future_rows_rejected"] == 1


def test_validate_freshness_can_prove_close_from_timeframe():
    from data_integrity import validate_freshness
    as_of = pd.Timestamp("2026-09-04T12:30:00Z")
    df = pd.DataFrame({"date": ["2026-09-04T11:00:00Z", "2026-09-04T12:00:00Z"]})
    out, meta = validate_freshness(df, as_of=as_of, require_closed=True, timeframe="1h")
    assert list(out["date"]) == [pd.Timestamp("2026-09-04T11:00:00Z")]
    assert meta["ok"]


def test_pit_env_override_survives_fresh_process(tmp_path):
    import os, subprocess, sys
    env=os.environ.copy()
    env["TRADINGBOT_STATE_DIR"] = str(tmp_path / "state")
    env["TRADINGBOT_PIT_DATA_DIR"] = str(tmp_path / "pit-override")
    code="import runtime_config; print(runtime_config.PIT_DATA_DIR)"
    out=subprocess.check_output([sys.executable, "-c", code], cwd=Path(__file__).parent, env=env, text=True).strip()
    assert Path(out) == tmp_path / "pit-override"


def test_cost_calibration_does_not_double_count_legacy_all_in_cost():
    from cost_model import calibrate_cost_from_fills
    out = calibrate_cost_from_fills([{"realized_cost_bps": 100, "fee_bps": 20}] * 10)
    assert out["median_bps"] == 100


def test_cost_calibration_combines_components_only_when_total_not_supplied():
    from cost_model import calibrate_cost_from_fills
    out = calibrate_cost_from_fills([{"slippage_bps": 80, "fee_bps": 20}] * 10)
    assert out["median_bps"] == 100
    out2 = calibrate_cost_from_fills([{"total_realized_cost_bps": 95, "slippage_bps": 80, "fee_bps": 20}] * 10)
    assert out2["median_bps"] == 95


def test_multi_horizon_exposes_consensus_not_probability(monkeypatch):
    import multi_horizon as mh
    specs=(mh.HorizonModelSpec("SHORT",2),mh.HorizonModelSpec("MEDIUM",7),mh.HorizonModelSpec("LONG",30))
    def fake_fit(*args, **kwargs):
        return {"fitted":True,"calibrated":True,"probability_up":0.60,"probability_long_profitable":0.65,
                "probability_exit_profitable":0.70,"probability_short_profitable":None,"oos_samples":120,
                "selection_auc":0.65,"selection_brier_skill_score":0.1,"selection_brier":0.18,"drift":{"status":"ok"},
                "horizon_code": {2:"SHORT",7:"MEDIUM",30:"LONG"}[kwargs["horizon"]]}
    monkeypatch.setattr(mh, "fit_live_calibrated", fake_fit)
    monkeypatch.setattr(mh, "MIN_MODEL_OOS_SAMPLES", 40)
    monkeypatch.setattr(mh, "MAX_MODEL_BRIER", 0.25)
    df=pd.DataFrame({"date":pd.date_range("2025-01-01", periods=100, freq="D"), "close":np.arange(100)+100})
    out=mh.fit_all_horizons(df, specs=specs)
    assert out["probability_up"] == 0.60
    assert abs(out["cross_horizon_directional_consensus_score"] - 0.20) < 1e-12
    assert "not_calibrated_single_event_probability" in out["cross_horizon_probability_semantics"]


def test_ayar_is_instrument_specific_commodity_fund_calendar():
    import market_calendar as mc
    assert mc.market_class("عیار") == "iran_gold_fund"
    st = mc.session_state("عیار", "2026-08-18T09:30:00Z")
    assert st["class"] == "iran_gold_fund"
    assert st["intraday_hours_local"]["open"] == (11, 45)
    assert st["intraday_hours_local"]["close"] == (18, 0)


def test_ai_serializer_drops_derived_evidence_container():
    from ai_second_opinion import _serialize_evidence
    text = _serialize_evidence({"symbol":"BTC", "derived_evidence":{"probability_up":0.99,"regime":"bull"}, "market_snapshot":{"close":1}})
    assert "probability_up" not in text


def test_journal_nobitex_aliases_resolve_to_irt(monkeypatch):
    import watchlist_analysis as w
    import pandas as pd
    calls=[]
    sample=pd.DataFrame({"date":pd.date_range("2026-09-01", periods=2, freq="h", tz="UTC"), "open":[1,2],"high":[2,3],"low":[0.5,1.5],"close":[1.5,2.5],"volume":[10,11]})
    monkeypatch.setattr(w, "fetch_nobitex", lambda symbol, **kwargs: calls.append((symbol,kwargs)) or sample.copy())
    out=w._history_for_journal("BTC/Nobitex", False)
    assert len(out) == 2
    assert calls and calls[0][0] == "BTCIRT"


def test_cost_model_uses_canonical_instrument_aliases():
    from cost_model import round_trip_cost_bps
    assert round_trip_cost_bps("BTC/Nobitex") == round_trip_cost_bps("BTCIRT") == 35.0
    assert round_trip_cost_bps("عیار (طلا)") == round_trip_cost_bps("عیار") == 30.0
    assert round_trip_cost_bps("سیلور (نقره)") == round_trip_cost_bps("سیلور") == 35.0


def test_decision_uses_single_horizon_profit_probabilities_not_cross_horizon(monkeypatch):
    import decision_engine as de
    from types import SimpleNamespace
    r=SimpleNamespace(symbol="BTC/Nobitex", final_score=.9, probability_up=.8, data_quality=.99,
                      time_horizon="MEDIUM", factors=[], metadata={"probability_model": {
                          "fitted": True, "calibrated": True, "oos_samples": 120,
                          "selection_auc": .62, "selection_brier_skill_score": .08, "selection_brier": .18,
                          "probability_long_profitable": .61, "probability_exit_profitable": .42,
                          "cross_horizon_long_profitable": .99, "cross_horizon_exit_profitable": .01,
                          "drift": {"status":"ok"}, "profit_model_oos": {
                              "long":{"oos_samples":120,"calibrated":True,"oos_ece":.01,"oos_brier":.18},
                              "exit":{"oos_samples":120,"calibrated":True,"oos_ece":.01,"oos_brier":.18}},
                          "expected_long_net_return_pct": 1.0, "expected_exit_avoided_loss_pct": 1.0,
                          "horizon_code":"MEDIUM"}})
    d=de.make_final_decision(r, {})
    assert d.probability_long_profitable_pct == 61.0
    assert d.probability_exit_profitable_pct == 42.0


def test_model_health_does_not_use_locked_final_test_metrics(monkeypatch):
    import decision_engine as de
    from types import SimpleNamespace
    meta={"fitted":True,"calibrated":True,"oos_samples":120,
          "selection_auc":.60,"selection_brier_skill_score":.06,"selection_brier":.18,
          "edge_vs_baseline":-0.40,"oos_brier":0.90,"live_drift":{"status":"ok"}}
    r=SimpleNamespace(metadata={"probability_model":meta})
    ok, reason=de._model_health_ok(r, decision_mode="paper")
    assert ok and reason == "ok"


def test_market_open_status_preserves_unknown_holiday_provider(monkeypatch):
    import market_calendar as mc
    monkeypatch.setattr(mc, "_HOLIDAY_PROVIDER", None)
    assert mc.market_open_status("عیار", "2026-08-15T12:00:00Z") == "UNKNOWN"


def test_counterfactual_sell_is_not_a_synthetic_short():
    from trade_journal import _counterfactual_outcomes
    out=_counterfactual_outcomes({"price_at_analysis":100.0,"symbol":"BTCIRT"}, 110.0)
    assert out["SELL"] is None
    assert out["EXIT_LONG"] is None
    assert out["SHORT_OPEN"] is None


def test_probability_attachment_selects_requested_horizon(monkeypatch):
    import watchlist_analysis as w
    from types import SimpleNamespace
    df=pd.DataFrame({"date":pd.date_range("2026-09-01", periods=3, freq="D"), "close":[1,2,3]})
    calls={}
    def fake_infer(*args, **kwargs):
        calls["selected_horizon_days"] = kwargs.get("selected_horizon_days")
        models={
            "SHORT":{"probability_up":.51,"horizon_code":"SHORT","fitted":True,"calibrated":True},
            "MEDIUM":{"probability_up":.61,"horizon_code":"MEDIUM","fitted":True,"calibrated":True},
            "LONG":{"probability_up":.71,"horizon_code":"LONG","fitted":True,"calibrated":True},
        }
        code={2:"SHORT",7:"MEDIUM",30:"LONG"}[kwargs["selected_horizon_days"]]
        return {"horizon_models":models,"selected_horizon":code,"selected_horizon_model":models[code]}
    monkeypatch.setattr(w, "infer_all_horizons", fake_infer, raising=False)
    r=SimpleNamespace(symbol="BTC/Nobitex", metadata={}, probability_up=None)
    # avoid the module-level import by patching model_service used inside the function
    import model_service
    monkeypatch.setattr(model_service, "infer_all_horizons", fake_infer)
    w._attach_probability(r, df, 30, research_fit=False)
    assert calls["selected_horizon_days"] == 30
    assert r.probability_up == .71
    assert r.metadata["selected_horizon"] == "LONG"
