import json
from types import SimpleNamespace

import pandas as pd


def _healthy_report(*, production=True):
    r = SimpleNamespace()
    r.symbol = "BTC/Nobitex"
    r.final_score = 0.8
    r.recommendation = "تمایل به خرید"
    r.time_horizon = "کوتاه‌مدت"
    r.data_quality = 0.95
    r.probability_up = 0.75
    r.factors = []
    r.metadata = {
        "production_mode": production,
        "probability_model": {
            "fitted": True,
            "calibrated": True,
            "oos_samples": 120,
            "edge_vs_baseline": 0.05,
            "oos_brier": 0.12,
            "drift": {"status": "ok"},
            "probability_long_profitable": 0.75,
            "probability_short_profitable": 0.25,
            "expected_long_net_return_pct": 0.8,
            "expected_short_net_return_pct": -0.6,
        },
        "event_risk": {"score": 0.0, "level": "normal", "hits": []},
    }
    return r


def test_production_champion_gate_cannot_be_bypassed_by_missing_mode(monkeypatch):
    import decision_engine

    monkeypatch.setattr(decision_engine, "REQUIRE_CHAMPION_FOR_PRODUCTION", True)
    r = _healthy_report(production=True)
    d = decision_engine.make_final_decision(r, {"status": "success", "recommendation": "BUY", "confidence_pct": 80})
    assert d.risk_gate == "blocked:model:no_valid_champion"


def test_websocket_current_centrifugo_push_is_normalized_with_source_time():
    from nobitex_stream import NobitexStream

    seen = []
    stream = NobitexStream(["BTCUSDT"], seen.append)

    class WS:
        def __init__(self):
            self.sent = []
        def send(self, value):
            self.sent.append(value)

    ws = WS()
    stream._handle_message(
        ws,
        {"push": {"channel": "public:orderbook-BTCUSDT", "pub": {"offset": 42, "data": {
            "asks": [["101", "1"]], "bids": [["100", "2"]], "lastTradePrice": "100.5",
            "lastUpdate": 1726651067347,
        }}}},
        "2026-08-18T00:00:00+00:00",
    )
    assert len(seen) == 1
    event = seen[0]
    assert event["channel"] == "public:orderbook-BTCUSDT"
    assert event["sequence"] == 42
    assert event["event_time"] != event["received_at"]
    assert event["source"] == "nobitex_public_websocket"


def test_websocket_ping_is_echoed():
    from nobitex_stream import NobitexStream
    stream = NobitexStream(["BTCUSDT"], lambda _: None)

    class WS:
        def __init__(self):
            self.sent = []
        def send(self, value):
            self.sent.append(value)

    ws = WS()
    stream._handle_message(ws, {}, "2026-08-18T00:00:00+00:00")
    assert ws.sent == ["{}"]


def test_counterfactual_learning_uses_exit_semantics_not_synthetic_short():
    import trade_journal as tj

    entry = {
        "symbol": "BTCUSDT",
        "price_at_analysis": 100.0,
        "decision": {"label": "BUY"},
    }
    cf = tj._counterfactual_outcomes(entry, 105.0)
    assert cf["BUY"] > 0
    assert cf["SELL"] is None
    assert cf["EXIT_LONG"] is None
    assert cf["SHORT_OPEN"] is None
    assert cf["HOLD"] == 0.0
    assert "gross_return_pct" in cf


def test_cross_market_premium_features_do_not_become_all_nan_on_constant_premium():
    from data_fetcher import build_cross_market_features

    dates = pd.date_range("2026-01-01", periods=120, freq="h", tz="UTC")
    base = pd.DataFrame({
        "date": dates,
        "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 1000.0,
    })
    fx = base.copy(); fx[["open", "high", "low", "close"]] = 60000.0
    local = base.copy(); local[["open", "high", "low", "close"]] = 100.0 * 60000.0 * 1.02
    out = build_cross_market_features({
        "BTCUSDT": base, "BTCIRT": local, "ETHUSDT": base,
        "ETHIRT": local, "USDTIRT": fx,
    })
    assert out["btc_local_premium_zscore"].notna().all()
    assert out["btc_local_premium_zscore"].iloc[-1] == 0.0


def test_ai_unavailable_is_not_treated_as_hold():
    import decision_engine
    r = _healthy_report(production=False)
    d = decision_engine.make_final_decision(r, {"status": "unavailable", "recommendation": None})
    assert d.ai_available is False
