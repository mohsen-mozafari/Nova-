import json
from pathlib import Path


def test_runtime_config_is_valid():
    from runtime_config import validate_runtime_config
    r = validate_runtime_config(strict=True)
    assert r["ok"] is True


def test_newsapi_cache_bug_fixed_and_pit_filter(monkeypatch):
    import news_analyzer
    class Resp:
        def raise_for_status(self): pass
        def json(self):
            return {"status":"ok","articles":[
                {"title":"older","description":"","publishedAt":"2026-01-01T00:00:00Z","source":{"name":"A"},"url":"u1"},
                {"title":"newer","description":"","publishedAt":"2026-08-18T12:00:00Z","source":{"name":"B"},"url":"u2"},
            ]}
    monkeypatch.delenv("NEWSAPI_KEY", raising=False)
    monkeypatch.setenv("NEWSAPI_KEY","test")
    monkeypatch.setattr(news_analyzer, "get_with_retry", lambda *a, **k: Resp())
    news_analyzer._NEWSAPI_NEWS_CACHE.clear()
    out = news_analyzer.fetch_newsapi_headlines("gold", as_of="2026-08-18T00:00:00Z")
    assert list(out["title"]) == ["older"]


def test_event_clustering_and_asset_impact():
    from news_intelligence import aggregate
    rows = [
        {"title":"Fed hike worries pressure gold","published_at":"2026-08-18T09:00:00Z","source":"A"},
        {"title":"Fed rate hike may pressure gold","published_at":"2026-08-18T10:00:00Z","source":"B"},
        {"title":"Bitcoin ETF approved with large inflows","published_at":"2026-08-18T11:00:00Z","source":"C"},
    ]
    r=aggregate(rows)
    assert r["cluster_count"] <= 2
    assert "GOLD" in r["asset_impact"]
    assert r["clusters"]


def test_pit_event_store_filters_future():
    from pit_event_store import PITEventStore
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/"events.json"
        st=PITEventStore(p)
        st.write([
            {"id":"a","published_at":"2026-08-17T10:00:00Z","available_at":"2026-08-17T10:01:00Z"},
            {"id":"b","published_at":"2026-08-18T10:00:00Z","available_at":"2026-08-18T10:05:00Z"},
        ])
        r=st.query("2026-08-18T10:02:00Z")
        assert [x["id"] for x in r] == ["a"]


def test_dynamic_cost_and_execution_diagnostics():
    from cost_model import estimate_round_trip_cost
    from execution_simulator import estimate_fill
    c=estimate_round_trip_cost("BTCIRT", notional=500, depth_notional=1000, spread_bps=20, volatility_pct=6, liquidity_score=.5)
    assert c["round_trip_bps"] >= c["base_bps"]
    e=estimate_fill("BUY", 100, bid=99, ask=101, notional=500, depth_notional=1000, volatility_pct=6)
    assert 0 < e.assumptions["estimated_fill_probability"] <= 1
    assert 0 < e.assumptions["estimated_partial_fill_ratio"] <= 1


def test_snapshot_integrity():
    from decision_snapshot import build_snapshot, save_snapshot, verify_snapshot
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        s=build_snapshot(symbol="BTCIRT", as_of="2026-08-18T00:00:00Z", market={"p":1})
        path=save_snapshot(s,d)
        assert verify_snapshot(path)
        data=json.loads(path.read_text())
        data["market"]["p"]=2
        path.write_text(json.dumps(data))
        assert verify_snapshot(path) is False


def test_risk_quality_event_scaling():
    from risk_manager import RiskConfig, RiskManager
    cfg=RiskConfig(account_balance=100000, risk_per_trade_pct=1, max_portfolio_risk_pct=5)
    rm=RiskManager(cfg)
    normal=rm.calc_position(100, 2, data_quality=1.0, event_risk_level="normal", confidence_pct=100)
    degraded=rm.calc_position(100, 2, data_quality=.75, event_risk_level="high", confidence_pct=60)
    assert normal and degraded
    assert degraded["position_size"] < normal["position_size"]
