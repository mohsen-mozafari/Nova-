from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import pytest

import nova_tse_adapter
from nova_tse_adapter import Ticker


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, search_payload, history_payload, quote_payload=None):
        self.headers = {}
        self.search_payload = search_payload
        self.history_payload = history_payload
        self.quote_payload = quote_payload
        self.calls = []

    def get(self, url, timeout):
        self.calls.append((url, timeout))
        if "GetInstrumentSearch" in url:
            return FakeResponse(self.search_payload)
        if "GetClosingPriceDailyList" in url:
            return FakeResponse(self.history_payload)
        if "GetClosingPriceInfo" in url:
            if self.quote_payload is None:
                raise AssertionError("No current quote fixture was configured")
            return FakeResponse(self.quote_payload)
        raise AssertionError(f"Unexpected TSETMC URL: {url}")


def test_tsetmc_adapter_returns_the_expected_raw_history_shape():
    session = FakeSession(
        search_payload={
            "instrumentSearch": [
                {"insCode": "old-1", "lVal18AFC": "عیار", "lastDate": 0},
                {"insCode": "active-1", "lVal18AFC": "عیار", "lastDate": 20261127},
            ]
        },
        history_payload={
            "closingPriceDaily": [
                {
                    "dEven": 20261126,
                    "priceFirst": 1000,
                    "priceMax": 1120,
                    "priceMin": 980,
                    "pClosing": 1100,
                    "pDrCotVal": 1110,
                    "priceYesterday": 990,
                    "zTotTran": 25,
                    "qTotTran5J": 4500,
                    "qTotCap": 4950000,
                },
                {
                    "dEven": 20261127,
                    "priceFirst": 900,
                    "priceMax": 920,
                    "priceMin": 890,
                    "pClosing": 910,
                    "pDrCotVal": 915,
                    "priceYesterday": 900,
                    "zTotTran": 0,
                    "qTotTran5J": 0,
                    "qTotCap": 0,
                },
            ]
        },
    )

    history = Ticker("AYAR", adjust=False, session=session).history

    assert list(history.columns) == [
        "date", "last_trade_at", "last_trade_time", "open", "high", "low",
        "adjClose", "value", "volume", "count", "yesterday", "close",
    ]
    assert "last_trade_at" in history.columns
    assert "last_trade_time" in history.columns
    assert len(history) == 1
    assert history.iloc[0]["date"] == pd.Timestamp("2026-11-26")
    assert history.iloc[0]["close"] == 1110
    assert history.iloc[0]["adjClose"] == 1100
    assert history.iloc[0]["volume"] == 4500
    assert "GetInstrumentSearch/%D8%B9%DB%8C%D8%A7%D8%B1" in session.calls[0][0]
    assert "GetClosingPriceDailyList/active-1/0" in session.calls[1][0]


def test_tsetmc_adapter_rejects_unknown_or_inactive_symbols():
    session = FakeSession(
        search_payload={
            "instrumentSearch": [
                {"insCode": "inactive-1", "lVal18AFC": "ناموجود", "lastDate": 0}
            ]
        },
        history_payload={"closingPriceDaily": []},
    )
    with pytest.raises(ValueError, match="پیدا نشد"):
        _ = Ticker("ناموجود", session=session).history
    assert len(session.calls) == 1



def test_tsetmc_latest_quote_prefers_current_price_info_over_daily_history():
    session = FakeSession(
        search_payload={
            "instrumentSearch": [{
                "insCode": "active-ayar", "lVal18AFC": "عیار", "lastDate": 20261128,
            }]
        },
        history_payload={"closingPriceDaily": []},
        quote_payload={
            "closingPriceInfo": {
                "dEven": 20261128,
                "hEven": 120530,
                "pDrCotVal": 712345,
                "pClosing": 710000,
                "priceChange": 12345,
                "priceMin": 700000,
                "priceMax": 720000,
                "zTotTran": 100,
                "qTotTran5J": 123456,
            }
        },
    )

    quote = Ticker("AYAR", adjust=False, session=session).latest_quote

    assert quote["price"] == 712345.0
    assert quote["provider"] == "TSETMC /ClosingPrice/GetClosingPriceInfo"
    assert quote["unit"] == "ریال"
    assert quote["updated_at"] == "2026-11-28T08:35:30+00:00"
    assert quote["last_trade_time"] == "12:05:30"
    assert quote["day_change_pct"] == 12345.0
    assert quote["volume"] == 123456.0
    assert any("GetClosingPriceInfo/active-ayar" in url for url, _ in session.calls)


def _freeze_tsetmc_clock(monkeypatch):
    """Freeze the adapter's UTC wall clock for deterministic quote-time tests."""
    now = datetime(2026, 11, 29, 9, 0, 0, tzinfo=timezone.utc)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is None else now.astimezone(tz)

    monkeypatch.setattr(nova_tse_adapter, "datetime", FrozenDateTime)


def _tsetmc_quote_session(hhmmss):
    return FakeSession(
        search_payload={
            "instrumentSearch": [{
                "insCode": "active-ayar", "lVal18AFC": "عیار", "lastDate": 20261129,
            }]
        },
        history_payload={"closingPriceDaily": []},
        quote_payload={
            "closingPriceInfo": {
                "dEven": 20261129,
                "hEven": hhmmss,
                "pDrCotVal": 712345,
                "pClosing": 710000,
                "priceChange": 12345,
                "priceMin": 700000,
                "priceMax": 720000,
                "zTotTran": 100,
                "qTotTran5J": 123456,
            }
        },
    )


def test_tsetmc_latest_quote_marks_small_future_clock_skew_explicitly(monkeypatch):
    """A 30-second provider clock skew is tolerated but never hidden."""
    _freeze_tsetmc_clock(monkeypatch)
    session = _tsetmc_quote_session(123030)

    quote = Ticker("AYAR", adjust=False, session=session).latest_quote

    assert quote["timestamp_status"] == "within_clock_skew_tolerance"
    assert quote["future_skew_seconds"] == pytest.approx(30.0)
    assert quote["age_seconds"] == 0.0
    assert quote["is_live_quote"] is True
    assert quote["reported_trade_at"] == "2026-11-29T12:30:30+03:30"
    assert quote["updated_at"] == "2026-11-29T09:00:30+00:00"


def test_tsetmc_latest_quote_rejects_future_time_beyond_shared_tolerance(monkeypatch):
    """A 90-second future quote cannot be reported as live or age-zero."""
    _freeze_tsetmc_clock(monkeypatch)
    session = _tsetmc_quote_session(123130)

    quote = Ticker("AYAR", adjust=False, session=session).latest_quote

    assert quote["timestamp_status"] == "future_dated"
    assert quote["future_skew_seconds"] == pytest.approx(90.0)
    assert quote["age_seconds"] is None
    assert quote["updated_at"] is None
    assert quote["last_trade_at"] is None
    assert quote["reported_trade_at"] == "2026-11-29T12:31:30+03:30"
    assert quote["is_live_quote"] is False

