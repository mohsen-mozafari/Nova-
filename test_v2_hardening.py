import json
from pathlib import Path
import numpy as np, pandas as pd

def test_dual_cross_market():
    from data_fetcher import build_cross_market_features,generate_synthetic_data
    u=generate_synthetic_data(80,seed=1,start_price=100); fx=generate_synthetic_data(80,seed=2,start_price=60000); i=u.copy(); i["close"]=u.close*fx.close*1.02
    out=build_cross_market_features({"BTCUSDT":u,"BTCIRT":i,"ETHUSDT":u.copy(),"ETHIRT":i.copy(),"USDTIRT":fx})
    assert "btc_local_premium_pct" in out.columns and abs(float(out.btc_local_premium_pct.iloc[-1])-2)<.5

def test_orderbook_v3_first(monkeypatch):
    import data_fetcher; seen=[]
    class R:
        def raise_for_status(self): pass
        def json(self): return {"status":"ok","bids":[[100,2]],"asks":[[101,1]]}
    monkeypatch.setattr(data_fetcher,"get_with_retry",lambda url,**kw:(seen.append(url) or R()))
    x=data_fetcher.fetch_nobitex_orderbook("BTCUSDT"); assert x["best_bid"]==100 and "/v3/orderbook/BTCUSDT" in seen[0]

def test_news_dedupe():
    from news_analyzer import deduplicate_news,news_event_score
    n=pd.Timestamp.now(tz="UTC"); df=pd.DataFrame([{"title":"Fed cuts rates","description":"","published_at":n.isoformat(),"source":"Reuters","url":"a"},{"title":"Fed cuts rates","description":"dup","published_at":n.isoformat(),"source":"Google News","url":"b"},{"title":"Gold rally surge","description":"","published_at":n.isoformat(),"source":"Kitco","url":"c"}]); d=deduplicate_news(df); r=news_event_score(d); assert len(d)==2 and -1<=r["score"]<=1

def test_decision_blocks_unvalidated_probability(tmp_path,monkeypatch):
    import decision_engine; monkeypatch.chdir(tmp_path)
    class R: symbol="BTC"; final_score=.6; recommendation="خرید"; time_horizon="کوتاه‌مدت"; data_quality=.95; probability_up=.68; metadata={}
    d=decision_engine.make_final_decision(R(),{"recommendation":"BUY","confidence_pct":70,"horizon":"SHORT"})
    assert d.success_probability_pct is None
    assert d.risk_gate.startswith("blocked:model")
    assert d.data_quality_pct==95

def test_champion_challenger(tmp_path,monkeypatch):
    import trade_journal as tj; monkeypatch.chdir(tmp_path); tj.JOURNAL_PATH=str(tmp_path/"j.json"); tj.WEIGHTS_PATH=str(tmp_path/"w.json"); tj.MODEL_HEALTH_PATH=str(tmp_path/"h.json")
    rng=np.random.default_rng(7); e=[]
    for i in range(80):
        x=float(rng.normal())
        unrelated_noise=float(rng.normal(scale=4.0))
        e.append({
            "id":str(i),
            "final_score":x,
            "factors":{
                "f1":{"score":x,"weight":1},
                "f2":{"score":unrelated_noise,"weight":1},
            },
            "outcome_return_pct":2*x+rng.normal(scale=.15),
            "date":"2024-01-01",
            "resolve_after":"2024-01-01",
        })
    tj._save_journal(e); assert tj.learn_from_journal(min_samples=30)["status"]=="updated"
    (tmp_path/"h.json").write_text(json.dumps({"champion_holdout_accuracy":.99})); assert tj.learn_from_journal(min_samples=30)["status"]=="rejected_challenger"

def test_ai_model_default():
    import ai_second_opinion as a; s=Path(a.__file__).read_text(); assert "gemini-2.5-flash" in s and "no_bot_result_in_prompt" in s
