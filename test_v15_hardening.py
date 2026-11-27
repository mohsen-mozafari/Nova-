import json
from pathlib import Path
import pandas as pd
import numpy as np
import pytest

from dataset_contract import DatasetRequirement, validate_frame, expected_specs
from data_fetcher import align_time_series
from cost_model import estimate_round_trip_cost
from full_stack_replay import FullStackReplay


def frame(start="2026-01-01", periods=320, freq="h", offset=0):
    dates = pd.date_range(start, periods=periods, freq=freq, tz="UTC") + pd.Timedelta(hours=offset)
    base = 100 + np.arange(periods) * 0.05
    return pd.DataFrame({
        "date": dates, "open": base, "high": base + 1, "low": base - 1,
        "close": base + 0.2, "volume": np.full(periods, 1000.0)
    })


def test_alignment_is_backward_only_not_forward():
    a = frame(periods=10)
    b = frame(periods=10, offset=2)
    out = align_time_series({"a": a, "b": b}, timeframe="60", tolerance_multiplier=3)
    assert len(out["a"]) > 0
    # earliest a=00 cannot match future-only b=02 with backward direction
    assert pd.Timestamp(out["b"]["date"].iloc[0]) <= pd.Timestamp(out["a"]["date"].iloc[0])


def test_dataset_contract_blocks_bad_data():
    df = frame(periods=20)
    req = DatasetRequirement("nobitex", "BTCUSDT", "60", True, min_rows=50)
    result = validate_frame(df, req)
    assert not result["ok"]
    assert any("too_few_rows" in str(x) for x in result["errors"])


def test_cost_model_is_auditable():
    out = estimate_round_trip_cost("BTCUSDT", notional=1000, depth_notional=10000, spread_bps=20, volatility_pct=3, liquidity_score=.7)
    assert out["round_trip_bps"] >= out["base_bps"]
    assert out["assumptions"]["impact_model"]


def test_full_stack_replay_is_pit_and_has_no_live_external_calls(monkeypatch):
    calls = []
    monkeypatch.setattr("full_stack_replay.analyze_crypto", lambda *a, **k: type("R", (), {"final_score": 0.25})())
    frames = {k: frame(periods=340) for k in ["BTCIRT", "BTCUSDT", "ETHIRT", "ETHUSDT", "USDTIRT"]}
    replay = FullStackReplay(frames, timeframe="60", symbol="BTC", horizon=24)
    out = replay.replay(every_n_bars=40, min_history=250)
    assert out["status"] == "ok"
    assert out["point_in_time"] is True
    assert out["future_matching"] is False
    assert all(x["action"] in {"LONG_ENTRY", "LONG_EXIT", "NO_ACTION"} for x in out["decisions"])


def test_expected_specs_contains_dual_quotes_and_funds():
    req = {x.symbol for x in expected_specs()}
    assert {"BTCUSDT", "BTCIRT", "ETHUSDT", "ETHIRT", "USDTIRT", "عیار", "سیلور"}.issubset(req)


def test_cost_model_uses_full_bid_ask_width_for_round_trip_spread():
    out = estimate_round_trip_cost("BTCUSDT", notional=0, spread_bps=20)
    assert out["spread_bps"] == 20.0
    assert out["assumptions"]["spread_is_full_width"] is True


def test_nobitex_websocket_endpoint_is_current():
    import nobitex_stream
    assert nobitex_stream.WS_URL == "wss://wss.nobitex.ir/connection/websocket"


def test_nobitex_push_parses_json_string_and_persists_trade_symbol():
    from nobitex_stream import NobitexStream

    seen, stored = [], []
    stream = NobitexStream(["BTCUSDT"], seen.append, event_store=type("S", (), {"append": stored.append})())

    class WS:
        def send(self, value):
            pass

    stream._handle_message(
        WS(),
        {"push": {"channel": "public:trades-BTCUSDT", "pub": {
            "offset": 7,
            "data": '{"trades":[{"price":"100","amount":"1"}]}'
        }}},
        "2026-09-11T00:00:00+00:00",
    )
    assert len(seen) == 1
    assert len(stored) == 1
    assert stored[0]["symbol"] == "BTCUSDT"
    assert stored[0]["payload"]["trades"][0]["price"] == "100"


def test_nobitex_orderbook_gap_requests_reconnect_signal():
    import pytest
    from nobitex_stream import NobitexStream, _ResyncRequired

    stream = NobitexStream(["BTCUSDT"], lambda _: None)
    stream.orderbooks["BTCUSDT"].apply_snapshot([[100, 1]], [[101, 1]], sequence=10)

    class WS:
        def send(self, value):
            pass

    with pytest.raises(_ResyncRequired):
        stream._handle_message(
            WS(),
            {"push": {"channel": "public:orderbook-BTCUSDT", "pub": {
                "offset": 12,
                "data": {"asks": [[101, 1]], "bids": [[100, 1]], "lastTradePrice": "100", "lastUpdate": 1726581829816}
            }}},
            "2026-09-11T00:00:00+00:00",
        )
    assert stream.orderbooks["BTCUSDT"].resync_required is True


def test_orderbook_snapshot_is_loaded_before_ws_subscriptions(monkeypatch):
    import nobitex_stream

    calls = []
    def fake_fetch(symbol):
        calls.append(("snapshot", symbol))
        return {"bids": [(100, 2)], "asks": [(101, 3)]}

    monkeypatch.setattr("data_fetcher.fetch_nobitex_orderbook", fake_fetch)
    stream = nobitex_stream.NobitexStream(["BTCUSDT", "ETHUSDT"], lambda _: None)
    stream._prepare_orderbook_snapshots()

    assert calls == [("snapshot", "BTCUSDT"), ("snapshot", "ETHUSDT")]
    assert stream.orderbooks["BTCUSDT"].best_bid == 100.0
    assert stream.orderbooks["BTCUSDT"].best_ask == 101.0
    assert stream.orderbooks["BTCUSDT"].last_sequence is None
    assert stream.orderbooks["BTCUSDT"].resync_required is False
