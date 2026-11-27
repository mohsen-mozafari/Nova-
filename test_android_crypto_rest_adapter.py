from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

import pandas as pd
import pytest

ANDROID_PYTHON = Path(__file__).parent / "android" / "app" / "src" / "main" / "python"
sys.path.insert(0, str(ANDROID_PYTHON))
SPEC = importlib.util.spec_from_file_location(
    "nova_android_data_fetcher_under_test",
    ANDROID_PYTHON / "data_fetcher.py",
)
assert SPEC is not None and SPEC.loader is not None
android_data_fetcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(android_data_fetcher)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


def test_android_fetch_crypto_uses_binance_rest_and_returns_ohlcv(monkeypatch):
    calls = []
    payload = [
        [1700000000000, "35000.0", "35100.0", "34900.0", "35050.0", "12.5"],
        [1700003600000, "35050.0", "35200.0", "35000.0", "35150.0", "8.25"],
    ]

    def fake_get(url, *, params, timeout):
        calls.append((url, params, timeout))
        return FakeResponse(payload)

    monkeypatch.setattr(android_data_fetcher.requests, "get", fake_get)
    frame = android_data_fetcher.fetch_crypto(
        "BTC/USDT", exchange_id="binance", timeframe="1h", limit=2000
    )

    assert list(frame.columns) == ["date", "open", "high", "low", "close", "volume"]
    assert len(frame) == 2
    assert frame.iloc[0]["close"] == 35050.0
    assert frame.iloc[1]["volume"] == 8.25
    assert frame.iloc[0]["date"] == pd.Timestamp("2023-11-14 22:13:20", tz="UTC")
    assert calls == [(
        "https://api.binance.com/api/v3/klines",
        {"symbol": "BTCUSDT", "interval": "1h", "limit": 1000},
        20,
    )]


def test_android_fetch_crypto_rejects_unsupported_exchange_before_network(monkeypatch):
    def unexpected_get(*args, **kwargs):
        raise AssertionError("network must not be called for an unsupported exchange")

    monkeypatch.setattr(android_data_fetcher.requests, "get", unexpected_get)
    with pytest.raises(ValueError, match="does not support exchange"):
        android_data_fetcher.fetch_crypto("BTC/USDT", exchange_id="kucoin")


def test_android_fetch_crypto_reports_provider_errors(monkeypatch):
    monkeypatch.setattr(
        android_data_fetcher.requests,
        "get",
        lambda *args, **kwargs: FakeResponse({"code": -1121, "msg": "Invalid symbol."}),
    )
    with pytest.raises(ValueError, match="Invalid symbol"):
        android_data_fetcher.fetch_crypto("NOTREAL/USDT")
