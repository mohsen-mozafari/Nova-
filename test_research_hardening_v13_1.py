import pandas as pd
import pytest
from data_integrity import timeframe_seconds, tolerance_for_timeframe, annotate_candles, RawMarketDataRecorder
from data_fetcher import build_cross_market_features
from evolutionary_learner import evolve_context
from commodity_provider import fetch_silver
from execution_simulator import estimate_fill_from_orderbook
from news_intelligence import aggregate
from research_diagnostics import counterfactual_uplift, drift_level

def test_timeframe_aware_freshness_and_closed_candle():
    assert timeframe_seconds("1h") == 3600
    assert tolerance_for_timeframe("1h") == "5400s"
    df=pd.DataFrame({"date":["2026-08-18T10:00:00Z","2026-08-18T11:00:00Z"],"close":[100,101]})
    out=annotate_candles(df,timeframe="1h",now="2026-08-18T11:30:00Z")
    assert out["is_closed_candle"].tolist() == [True,False]

def test_cross_market_rows_are_coherent_and_backward():
    dates=pd.date_range("2026-01-01", periods=80, freq="h", tz="UTC")
    vals=100+pd.Series(range(80)).astype(float).to_numpy()
    base=pd.DataFrame({"date":dates,"close":vals})
    market={k:base.copy() for k in ["BTCUSDT","BTCIRT","ETHUSDT","ETHIRT","USDTIRT"]}
    out=build_cross_market_features(market,timeframe="1h")
    assert len(out)>0 and out["cross_market_coherent"].all()
    assert (out["btc_quote_skew_seconds"] <= 5400).all()

def test_silver_uses_tsetmc_default_when_no_override_is_configured(monkeypatch):
    """The Iranian SILVER fund is available from TSETMC by default; no plugin is required."""
    import data_fetcher

    monkeypatch.delenv("TRADINGBOT_SILVER_DATA_PATH", raising=False)
    monkeypatch.delenv("TRADINGBOT_SILVER_PROVIDER", raising=False)
    frame = data_fetcher.generate_synthetic_data(
        n=80, start_price=12_000, seed=43, drift=0.0002, vol=0.01
    )
    requested = []
    def fake_tsetmc(symbol):
        requested.append(symbol)
        return frame

    monkeypatch.setattr(data_fetcher, "fetch_tse_fund", fake_tsetmc)
    result = fetch_silver()

    assert requested == ["سیلور"]
    assert len(result) == 80
    assert result["close"].iloc[-1] > 0

def test_orderbook_execution_walks_multiple_levels():
    est=estimate_fill_from_orderbook("BUY",notional=1500,asks=[[100,5],[101,10]])
    assert est.expected_fill_price >= 100
    assert 0 < est.assumptions["fill_ratio"] <= 1
    assert est.assumptions["remaining_notional"] == 0

def test_news_separates_impact_from_sentiment():
    out=aggregate([{"title":"Fed cuts rates", "source":"A", "published_at":"2026-08-18T10:00:00Z"},{"title":"Federal Reserve cut rates", "source":"B", "published_at":"2026-08-18T10:30:00Z"}])
    assert out["cluster_count"] >= 1 and "asset_impact" in out and "impact_confidence" in out["clusters"][0]

def test_context_learner_purge_is_horizon_aware():
    from datetime import datetime, timezone, timedelta
    entries=[]; start=datetime(2020,1,1,tzinfo=timezone.utc)
    for i in range(120):
        entries.append({"symbol":"BTC","horizon_days":30,"regime":"bull","date":(start+timedelta(days=i)).isoformat(),"factors":{"a":{"score":1.0 if i%2 else -1.0}},"future_market_return_pct":0.8 if i%2 else -0.6})
    result=evolve_context(entries,min_samples=120,generations=1,final_frac=.2,promotion_frac=.15,validation_frac=.15)
    assert result.get("effective_purge_days",0) >= 30

def test_drift_and_counterfactual_helpers():
    assert drift_level(.05)=="normal" and drift_level(.25)=="high"
    cf=counterfactual_uplift({"BUY":1.0,"SELL":-1.0,"HOLD":0.0},"BUY")
    assert cf["opportunity_cost_pct"] == 0.0

def test_raw_recorder_is_immutable_payload_archiver(tmp_path):
    r=RawMarketDataRecorder(tmp_path)
    digest=r.append(source="test",symbol="BTCUSDT",payload={"p":1},received_at="2026-08-18T10:00:00Z")
    assert len(digest)==64
    files=list(tmp_path.rglob("*.jsonl")); assert len(files)==1
    assert '"payload_sha256"' in files[0].read_text()
