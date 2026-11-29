from datetime import datetime, timezone

import pandas as pd

import iran_fx_provider as fx


def _now():
    return datetime.now(timezone.utc)


def _latest(rate_id, price, *, sources=2, method="average"):
    stamp = _now().isoformat()
    return {
        "api": "nerkhara/v1",
        "generated_utc": stamp,
        "item": {
            "id": rate_id,
            "price": price,
            "updated_utc": stamp,
            "stale": False,
            "sources": sources,
            "method": method,
            "change_pct": 0.5,
            "low_24h": price * 0.99,
            "high_24h": price * 1.01,
            "spread_pct": 0.2,
        },
    }


def _history():
    return {
        "point": "daily mean reference",
        "points": [
            ["2026-11-26", 297000.0],
            ["2026-11-27", 298000.0],
            ["2026-11-28", 298300.0],
        ],
    }


def _mock_json(url):
    if "/latest/usd.json" in url:
        return _latest("usd", 298950.0, sources=2, method="average")
    if "/latest/usdt.json" in url:
        return _latest("usdt", 298988.0, sources=3, method="volume-weighted")
    if "/history/usd.json" in url or "/history/usdt.json" in url:
        return _history()
    if "api.bitpin.org/api/v1/mkt/tickers/" in url:
        return [{
            "symbol": "USDT_IRT",
            "price": "298351",
            "timestamp": _now().timestamp(),
            "daily_change_price": 0.68,
            "low": "294715",
            "high": "298600",
        }]
    if "tabloo/main/data/popular.json" in url:
        stamp = _now().isoformat()
        return {"data": [{
            "symbol": "USD_IRR_FREE",
            "price": 298700,
            "timestamp": stamp,
            "checked_at": stamp,
            "stale": False,
            "source": "tgju",
        }]}
    if "/api/v1/mkt/candles/" in url:
        last_hour = int(_now().timestamp() // 3600) * 3600 - 3600
        return [
            {"open": 298100, "high": 298500, "low": 298000, "close": 298300,
             "volume": 1500, "ts": last_hour - 3600, "resolution": "1h"},
            {"open": 298300, "high": 298700, "low": 298200, "close": 298600,
             "volume": 1800, "ts": last_hour, "resolution": "1h"},
        ]
    raise AssertionError(f"Unexpected URL in mocked FX provider: {url}")


def setup_function():
    fx._CACHE.clear()


def test_latest_usd_and_usdt_are_independent_fresh_toman_quotes(monkeypatch):
    monkeypatch.setattr(fx, "_get_json", _mock_json)

    snapshot = fx.latest_iran_fx_quotes()
    quotes = snapshot["quotes"]

    assert set(quotes) == {"usd", "usdt"}
    assert quotes["usd"]["unit"] == "تومان"
    assert quotes["usdt"]["unit"] == "تومان"
    assert quotes["usd"]["provider"] == "NerkhAra"
    assert quotes["usd"]["cross_checked_by"] == "Tabloo / TGJU snapshot"
    assert quotes["usdt"]["provider"] == "NerkhAra"
    assert quotes["usdt"]["cross_checked_by"] == "Bitpin public market ticker"
    assert quotes["usdt"]["cross_source_divergence_pct"] < 3.0
    assert quotes["usd"]["stale"] is False
    assert quotes["usdt"]["stale"] is False


def test_usdt_history_keeps_daily_history_and_validates_latest_quote(monkeypatch):
    monkeypatch.setattr(fx, "_get_json", _mock_json)

    frame = fx.fetch_usdt_irr_history(days_back=180)

    assert not frame.empty
    assert list(frame.columns) == ["date", "open", "high", "low", "close", "volume"]
    assert float(frame["close"].iloc[-1]) == 298988.0
    assert frame.attrs["quote_unit"] == "toman"
    assert frame.attrs["source_resolution"] == "daily_reference"
    assert frame.attrs["latest_quote"]["cross_checked_by"] == "Bitpin public market ticker"


def test_free_market_usd_history_is_separate_from_usdt_and_dxy(monkeypatch):
    monkeypatch.setattr(fx, "_get_json", _mock_json)

    frame = fx.fetch_usd_irr_history(days_back=180)

    assert not frame.empty
    assert float(frame["close"].iloc[-1]) == 298950.0
    assert frame.attrs["rate_id"] == "usd"
    assert frame.attrs["quote_unit"] == "toman"


def test_epoch_ticker_timestamp_is_parsed_as_seconds_not_nanoseconds():
    stamp = fx._timestamp(1795918675.809745)

    assert stamp is not None
    assert stamp.year == 2026
    assert stamp.tzinfo is not None


def test_hourly_usdt_irt_feed_is_bitpin_and_fresh_for_intraday_alignment(monkeypatch):
    monkeypatch.setattr(fx, "_get_json", _mock_json)

    frame = fx.fetch_usdt_irt_intraday(days_back=5)

    assert len(frame) == 2
    assert frame.attrs["provider"] == "Bitpin public USDT/IRT hourly candles"
    assert frame.attrs["quote_unit"] == "toman"
    assert frame.attrs["source_resolution"] == "1h"
    assert frame.attrs["latest_quote"]["stale"] is False
    assert float(frame["close"].iloc[-1]) == 298600.0
