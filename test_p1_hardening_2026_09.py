from datetime import datetime, timezone
import pandas as pd


def test_execution_state_machine_rejects_invalid_transition():
    from execution_state import ExecutionStateMachine
    x=ExecutionStateMachine(); x.transition("SUBMITTING"); x.transition("ACKNOWLEDGED"); x.transition("FILLED");
    try: x.transition("SUBMITTING")
    except ValueError: pass
    else: raise AssertionError("invalid execution transition was accepted")


def test_statistical_gate_requires_samples_and_positive_ci():
    from statistical_gates import edge_gate
    assert not edge_gate([.1]*30,[0]*30,min_samples=120)["eligible"]
    r=edge_gate([.01]*120,[0]*120,min_samples=120)
    assert r["eligible"]


def test_event_normalization_computes_surprise_and_decay():
    from event_intelligence import normalize_event
    out=normalize_event({"actual":3.4,"forecast":3.2,"previous":3.5,"importance":"high","event_time":"2026-09-10T00:00:00Z"}, as_of="2026-09-11T00:00:00Z")
    assert abs(out["surprise"]-.2)<1e-9
    assert out["surprise_direction"]==1
    assert 0<out["decay_weight"]<=1
    assert out["severity"]>=.8


def test_portfolio_missing_mark_blocks_equity():
    from portfolio_risk_manager import PortfolioRiskManager
    p=PortfolioRiskManager(1000); p.reserve_position("BTCIRT",1,100)
    ok,reasons=p.require_complete_marks({})
    assert not ok and "missing_mark:BTCIRT" in reasons


def test_prediction_registry_does_not_overwrite_resolved(tmp_path, monkeypatch):
    import prediction_registry as pr
    monkeypatch.setattr(pr, "PATH", tmp_path/"pred.json"); monkeypatch.setattr(pr,"LOCK_PATH",tmp_path/"pred.json.lock")
    pid=pr.create(symbol="BTCIRT",as_of="2026-09-01T00:00:00Z",horizon_spec={"value":2},recommendation="BUY")
    assert pr.resolve(pid,{"return":1})
    assert pr.resolve(pid,{"return":2}) is False
    row=pr.list_predictions()[0]
    assert row["outcome"]["return"]==1


def test_ablation_preserves_common_time_index():
    from ablation_engine import run_ablation
    df=pd.DataFrame({"date":pd.date_range("2026-01-01",periods=40,freq="D"),"a":range(40),"b":range(40),"close":range(1,41)})
    seen=[]
    r=run_ablation(df,{"a":["a"],"b":["b"]},lambda x: seen.append(len(x)) or {"score":1})
    assert seen==[40,40]
    assert r["a"]["status"]=="ok"
