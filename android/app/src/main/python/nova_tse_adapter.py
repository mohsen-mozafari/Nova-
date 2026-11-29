"""Android-only TSETMC history adapter.

The Android NOVA data_fetcher consumes only the Ticker(..., adjust=False).history
interface from pytse-client. This module implements that surface using the
public HTTPS TSETMC APIs and the requests/pandas packages already in the APK.
The desktop application continues to use upstream pytse-client.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from typing import Any

import pandas as pd
import requests

from market_quality import FUTURE_TIMESTAMP_TOLERANCE_SECONDS


_API = "https://cdn.tsetmc.com/api"
_SEARCH_URL = _API + "/Instrument/GetInstrumentSearch/{}"
_HISTORY_URL = _API + "/ClosingPrice/GetClosingPriceDailyList/{}/0"
_LATEST_INFO_URL = _API + "/ClosingPrice/GetClosingPriceInfo/{}"
_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9,fa-IR;q=0.8,fa;q=0.7",
    "Cache-Control": "no-cache",
    "Origin": "https://www.tsetmc.com",
    "Pragma": "no-cache",
    "Referer": "https://www.tsetmc.com/",
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 13; Mobile) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Mobile Safari/537.36"
    ),
}
_HISTORY_COLUMNS = [
    "date", "last_trade_at", "last_trade_time",
    "open", "high", "low", "adjClose",
    "value", "volume", "count", "yesterday", "close",
]


def _normalize_symbol(value: Any) -> str:
    symbol = str(value or "").strip()
    symbol = symbol.replace("ي", "ی").replace("ك", "ک").replace("\u200c", "")
    aliases = {
        "AYAR": "عیار",
        "عیار (طلا)": "عیار",
        "عیار(طلا)": "عیار",
    }
    return aliases.get(symbol.upper(), aliases.get(symbol, symbol))


def _to_int(value: Any, default: int = 0) -> int:
    if value is None or value == "":
        return default
    try:
        return int(float(str(value).replace(",", "").strip()))
    except (TypeError, ValueError, OverflowError):
        return default


class Ticker:
    """Small compatibility wrapper for the Ticker.history API used by NOVA."""

    def __init__(
        self,
        symbol: str,
        adjust: bool = False,
        *,
        timeout: float = 20.0,
        session: Any = None,
    ) -> None:
        if adjust:
            raise NotImplementedError(
                "Android TSETMC adapter supports raw prices only; pass adjust=False."
            )
        normalized = _normalize_symbol(symbol)
        if not normalized:
            raise ValueError("TSETMC symbol must not be empty.")
        self.symbol = normalized
        self.adjust = False
        self.timeout = float(timeout)
        self._session = session or requests.Session()
        self._session.headers.update(_HEADERS)
        self._ins_code: str | None = None
        self._history: pd.DataFrame | None = None

    def _get_json(self, url: str) -> dict[str, Any]:
        try:
            response = self._session.get(url, timeout=self.timeout)
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise RuntimeError(f"خطا در دریافت داده از TSETMC: {exc}") from exc
        if not isinstance(payload, dict):
            raise RuntimeError("پاسخ TSETMC ساختار JSON مورد انتظار را ندارد.")
        return payload

    def _resolve_instrument_code(self) -> str:
        if self._ins_code:
            return self._ins_code

        url = _SEARCH_URL.format(quote(self.symbol, safe=""))
        payload = self._get_json(url)
        rows = payload.get("instrumentSearch") or []
        exact_matches = [
            row for row in rows
            if isinstance(row, dict)
            and _normalize_symbol(row.get("lVal18AFC")) == self.symbol
        ]
        active = [
            row for row in exact_matches
            if _to_int(row.get("lastDate")) > 0
            and str(row.get("insCode") or "").strip()
        ]
        if not active:
            raise ValueError(f"نماد فعال «{self.symbol}» در TSETMC پیدا نشد.")
        self._ins_code = str(active[0]["insCode"])
        return self._ins_code

    @property
    def index(self) -> str:
        return self._resolve_instrument_code()

    @property
    def latest_quote(self) -> dict[str, Any]:
        """Fetch the current TSETMC quote independently from daily history.

        When the market is open this endpoint can expose a fresher last-traded
        price than GetClosingPriceDailyList. A stale/closed-market response is
        explicitly marked rather than being presented as a live quote.
        """
        ins_code = self._resolve_instrument_code()
        payload = self._get_json(_LATEST_INFO_URL.format(ins_code))
        info = payload.get("closingPriceInfo")
        if not isinstance(info, dict):
            raise ValueError("TSETMC current quote response has no closingPriceInfo object")

        price = _to_int(
            info.get("pDrCotVal")
            or info.get("lastPrice")
            or info.get("pl")
            or info.get("pClosing")
        )
        if price <= 0:
            raise ValueError("TSETMC current quote contains no positive last price")

        raw_date = str(info.get("dEven") or info.get("date") or "").strip()
        if len(raw_date) < 8 or not raw_date[:8].isdigit():
            raise ValueError("TSETMC current quote has no valid Gregorian trade date")
        day = datetime.strptime(raw_date[:8], "%Y%m%d")
        raw_time = _to_int(info.get("hEven") or info.get("lastTradeTime"), 0)
        hour, minute, second = raw_time // 10000, (raw_time // 100) % 100, raw_time % 100
        valid_clock = 0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59
        local_tz = timezone(timedelta(hours=3, minutes=30))
        updated = (
            datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=local_tz)
            if valid_clock else datetime(day.year, day.month, day.day, tzinfo=local_tz)
        )
        now = datetime.now(timezone.utc)
        updated_utc = updated.astimezone(timezone.utc)
        delta = (now - updated_utc).total_seconds()
        future_skew_seconds = max(0.0, -delta)
        timestamp_status = (
            "future_dated"
            if future_skew_seconds > FUTURE_TIMESTAMP_TOLERANCE_SECONDS
            else "within_clock_skew_tolerance"
            if future_skew_seconds > 0
            else "valid"
        )
        timestamp_trusted = timestamp_status != "future_dated"
        age_seconds = max(0.0, delta) if timestamp_trusted else None
        return {
            "symbol": self.symbol,
            "instrument_code": ins_code,
            "price": float(price),
            "unit": "ریال",
            "provider": "TSETMC /ClosingPrice/GetClosingPriceInfo",
            "updated_at": updated_utc.isoformat() if timestamp_trusted else None,
            "last_trade_at": updated.isoformat() if timestamp_trusted else None,
            "reported_trade_at": updated.isoformat(),
            "last_trade_time": f"{hour:02d}:{minute:02d}:{second:02d}" if valid_clock else "",
            "age_seconds": age_seconds,
            "timestamp_status": timestamp_status,
            "future_skew_seconds": round(future_skew_seconds, 3),
            "is_live_quote": bool(
                timestamp_trusted and age_seconds is not None and age_seconds <= 6 * 3600
            ),
            "day_change_pct": float(info.get("priceChange") or 0.0),
            "day_low": float(info.get("priceMin") or 0.0),
            "day_high": float(info.get("priceMax") or 0.0),
            "volume": float(info.get("qTotTran5J") or 0.0),
            "trade_count": int(info.get("zTotTran") or 0),
        }

    @property
    def history(self) -> pd.DataFrame:
        if self._history is not None:
            return self._history

        ins_code = self._resolve_instrument_code()
        payload = self._get_json(_HISTORY_URL.format(ins_code))
        rows = payload.get("closingPriceDaily") or []
        records: list[dict[str, Any]] = []

        for row in rows:
            if not isinstance(row, dict) or _to_int(row.get("zTotTran")) <= 0:
                continue
            raw_date = str(row.get("dEven") or "").strip()
            if len(raw_date) < 8 or not raw_date[:8].isdigit():
                continue
            try:
                day = datetime.strptime(raw_date[:8], "%Y%m%d")
            except ValueError:
                continue

            raw_time = _to_int(row.get("hEven"), 0)
            hour, minute, second = raw_time // 10000, (raw_time // 100) % 100, raw_time % 100
            valid_clock = 0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59
            last_trade_time = f"{hour:02d}:{minute:02d}:{second:02d}" if valid_clock else ""
            last_trade_at = (
                datetime(day.year, day.month, day.day, hour, minute, second,
                         tzinfo=timezone(timedelta(hours=3, minutes=30))).isoformat()
                if valid_clock else None
            )
            records.append({
                "date": day,
                "last_trade_at": last_trade_at,
                "last_trade_time": last_trade_time,
                "open": _to_int(row.get("priceFirst")),
                "high": _to_int(row.get("priceMax")),
                "low": _to_int(row.get("priceMin")),
                # Match pytse-client's raw-history column semantics.
                "adjClose": _to_int(row.get("pClosing")),
                "value": _to_int(row.get("qTotCap")),
                "volume": _to_int(row.get("qTotTran5J")),
                "count": _to_int(row.get("zTotTran")),
                "yesterday": _to_int(row.get("priceYesterday")),
                "close": _to_int(row.get("pDrCotVal")),
            })

        if not records:
            self._history = pd.DataFrame(columns=_HISTORY_COLUMNS)
            return self._history

        frame = pd.DataFrame.from_records(records, columns=_HISTORY_COLUMNS)
        frame["date"] = pd.to_datetime(frame["date"])
        self._history = (
            frame.sort_values("date", kind="stable")
            .drop_duplicates(subset=["date"], keep="last")
            .reset_index(drop=True)
        )
        return self._history
