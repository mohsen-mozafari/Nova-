import json
from datetime import datetime, timedelta, timezone
import numpy as np


def _entries(n=180, symbol="BTCIRT"):
    rng = np.random.default_rng(42)
    rows = []
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    for i in range(n):
        x = rng.normal(size=3)
        market_ret = float(0.8 * x[0] - 0.3 * x[1] + rng.normal(scale=0.5))
        rows.append({
            "id": str(i), "date": (start + timedelta(days=i)).isoformat(),
            "symbol": symbol, "horizon_days": 1, "regime": "bull",
            "factors": {f"f{j}": {"score": float(x[j])} for j in range(3)},
            "outcome_return_pct": market_ret,
            "future_market_return_pct": market_ret,
            "outcome_net_return_pct": market_ret - 0.35,
            "decision": {"label": "BUY" if i % 2 == 0 else "SELL"},
        })
    return rows


def test_learner_target_is_not_policy_conditioned():
    from evolutionary_learner import _feature_matrix
    rows = _entries(20)
    rows[0]["outcome_net_return_pct"] = -100.0  # must not affect y when gross market return is positive
    X, y, ret = _feature_matrix(rows, ["f0", "f1", "f2"])
    assert y[0] == 1
    assert ret[0] == rows[0]["outcome_return_pct"]


def test_learner_final_holdout_is_report_only():
    from evolutionary_learner import evolve_context
    rows = _entries(180)
    res = evolve_context(rows, min_samples=120, generations=4, seed=7)
    assert res["status"] in {"updated", "rejected_challenger"}
    assert res["final_holdout_locked"] is True
    assert res["promotion_samples"] > 0
    assert res["final_holdout_samples"] > 0
    assert "incumbent_promotion_accuracy" in res
    assert "incumbent_holdout_accuracy" not in res


def test_orderbook_failure_blocks_new_entry_but_keeps_candle_processing():
    from trading_engine import TradingEngine
    from risk_manager import RiskConfig
    cfg = RiskConfig(account_balance=10000)
    engine = TradingEngine(cfg, orderbook_fetcher=lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    engine.process_candle(100, 102, 99, 101, "2026-01-01T00:00:00Z", signal=1, atr_value=1)
    engine.process_candle(101, 103, 100, 102, "2026-01-01T01:00:00Z", signal=1, atr_value=1)
    assert engine.state.position is None
    assert "orderbook_unavailable" in getattr(engine, "last_error", "")


def test_mixed_persian_english_sentiment_uses_both_languages():
    from news_analyzer import score_text_sentiment
    mixed = score_text_sentiment("بازار رشد کرد after ETF approval and rally")
    assert mixed > 0


def test_backtester_uses_symbol_central_base_cost():
    import numpy as np, pandas as pd
    from backtester import Backtester
    from risk_manager import RiskConfig
    class FlatStrategy:
        def generate_signals(self, df):
            out=df.copy(); out["signal"]=0; return out
    df=pd.DataFrame({"date":pd.date_range("2026-01-01", periods=20, freq="h", tz="UTC"), "open":100.0,"high":101.0,"low":99.0,"close":100.0,"volume":1000.0})
    bt=Backtester(df, FlatStrategy(), RiskConfig(account_balance=1000), symbol="BTCIRT")
    assert round(2*(bt.risk_config.fee_pct + bt.risk_config.slippage_pct), 4) == 0.35


def test_pit_event_store_appends_and_upserts(tmp_path):
    from pit_event_store import PITEventStore
    store = PITEventStore(tmp_path / "events.json")
    a = {"event_id": "a", "published_at": "2026-01-01T00:00:00Z", "available_at": "2026-01-01T00:01:00Z", "assets": ["BTC"], "headline": "A"}
    b = {"event_id": "b", "published_at": "2026-01-02T00:00:00Z", "available_at": "2026-01-02T00:01:00Z", "assets": ["ETH"], "headline": "B"}
    store.write([a]); store.write([b])
    rows = store.query("2026-01-03T00:00:00Z")
    assert [r["event_id"] for r in rows] == ["a", "b"]
    store.write([{**a, "headline": "A2"}])
    rows = store.query("2026-01-03T00:00:00Z")
    assert len(rows) == 2 and next(r for r in rows if r["event_id"] == "a")["headline"] == "A2"


def test_pit_event_store_is_point_in_time(tmp_path):
    from pit_event_store import PITEventStore
    store = PITEventStore(tmp_path / "events.json")
    store.write([
        {"event_id": "past", "available_at": "2026-01-01T00:00:00Z", "assets": ["BTC"]},
        {"event_id": "future", "available_at": "2026-01-03T00:00:00Z", "assets": ["BTC"]},
    ])
    rows = store.query("2026-01-02T00:00:00Z", assets=["BTC"])
    assert [r["event_id"] for r in rows] == ["past"]


def test_cross_market_alignment_does_not_use_two_day_stale_match():
    import pandas as pd
    from watchlist_analysis import _cross_features_for_price
    from data_integrity import tolerance_for_timeframe
    price = pd.DataFrame({"date": pd.to_datetime(["2026-01-10T00:00:00Z", "2026-01-10T01:00:00Z"])})
    cross = pd.DataFrame({"date": pd.to_datetime(["2026-01-08T23:00:00Z"]), "btc_usdt_return": [1.0], "usdt_irt": [100.0]})
    out = _cross_features_for_price(price, cross, "BTC")
    assert out["btc_usdt_return"].isna().all()


def test_independent_ai_evidence_contains_history_without_bot_outputs():
    import pandas as pd
    from types import SimpleNamespace
    from watchlist_analysis import _ai_evidence
    dates = pd.date_range("2026-01-01", periods=50, freq="h", tz="UTC")
    price = pd.DataFrame({"date": dates, "open": 100.0, "high": 101.0, "low": 99.0, "close": range(100,150), "volume": 10.0})
    report = SimpleNamespace(symbol="BTC/Nobitex", metadata={"as_of": dates[-1].isoformat(), "source_quality": {}, "final_score": 0.9, "probability_up": 0.9}, factors=[])
    packet = _ai_evidence(report, {"USDT": 1}, price_df=price)
    flat = str(packet)
    assert "probability_up" not in flat and "final_score" not in flat and "market_history" in packet


def test_provenance_chain_is_parent_linked():
    from provenance_chain import build_chain
    p = build_chain(raw={"a": 1}, pit={"b": 2}, features={"c": 3}, model={"d": 4}, ai={"e": 5}, risk={"f": 6}, decision={"g": 7})
    assert p["chain_hashes"]["decision"] == p["root_hash"]
    assert p["chain_hashes"]["raw"] != p["chain_hashes"]["pit"]
    assert p["payload_hashes"]["raw"]
