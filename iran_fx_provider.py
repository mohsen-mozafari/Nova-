"""Read-only Iranian free-market USD and USDT quote aggregation.

Primary source: NerkhAra's documented public, keyless JSON API. It publishes
multi-source averages/volume-weighted prices, UTC update times, stale flags and
daily history. Secondary validation/fallbacks:
- Bitpin public USDT/IRT ticker (exchange event timestamp, no API key).
- Tabloo's public TGJU-derived USD snapshot (timestamp + stale flag).

All local-currency prices are normalized to toman. No synthetic prices are made.
"""
from __future__ import annotations

from datetime import datetime, timezone
import time
from typing import Any

import pandas as pd
import requests

from http_utils import get_with_retry

NERKHARA_BASE = "https://nerkhara.com/api/v1"
BITPIN_TICKERS_URL = "https://api.bitpin.org/api/v1/mkt/tickers/"
TABLOO_POPULAR_URL = "https://raw.githubusercontent.com/hidevs/tabloo/main/data/popular.json"
MAX_LATEST_AGE_SECONDS = 90 * 60
MAX_CROSS_SOURCE_DIVERGENCE_PCT = 3.0
_CACHE: dict[str, tuple[float, Any]] = {}
_CACHE_SECONDS = 180


def _cached(key: str, fetch):
    now = time.monotonic()
    item = _CACHE.get(key)
    if item and now - item[0] < _CACHE_SECONDS:
        return item[1]
    value = fetch()
    _CACHE[key] = (now, value)
    return value


def _get_json(url: str) -> Any:
    response = get_with_retry(url, max_retries=2, timeout=15,
                              headers={"User-Agent": "NOVA-Android/15.14"})
    response.raise_for_status()
    return response.json()


def _timestamp(value: Any) -> pd.Timestamp | None:
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and value.strip().replace(".", "", 1).isdigit()):
            numeric = float(value)
            unit = "ms" if numeric >= 100_000_000_000 else "s"
            ts = pd.to_datetime(numeric, unit=unit, utc=True, errors="coerce")
        else:
            ts = pd.to_datetime(value, utc=True, errors="coerce")
        return None if pd.isna(ts) else ts
    except Exception:
        return None


def _is_fresh(stamp: pd.Timestamp | None, max_age: int = MAX_LATEST_AGE_SECONDS) -> bool:
    if stamp is None:
        return False
    age = (pd.Timestamp.now(tz="UTC") - stamp).total_seconds()
    return -300 <= age <= max_age


def _nerkhara_latest(rate_id: str) -> dict[str, Any]:
    payload = _cached(
        f"nerkhara-latest-{rate_id}",
        lambda: _get_json(f"{NERKHARA_BASE}/latest/{rate_id}.json"),
    )
    item = payload.get("item") if isinstance(payload, dict) else None
    if not isinstance(item, dict):
        raise ValueError(f"NerkhAra returned no item for {rate_id}")
    price = float(item.get("price") or 0.0)
    if price <= 0:
        raise ValueError(f"NerkhAra returned invalid price for {rate_id}")
    stamp = _timestamp(item.get("updated_utc") or payload.get("generated_utc"))
    stale = bool(item.get("stale")) or not _is_fresh(stamp)
    return {
        "id": rate_id,
        "price": price,
        "unit": "تومان",
        "provider": "NerkhAra",
        "source_count": int(item.get("sources") or 0),
        "method": str(item.get("method") or "unknown"),
        "spread_pct": item.get("spread_pct"),
        "change_pct": item.get("change_pct"),
        "low_24h": item.get("low_24h"),
        "high_24h": item.get("high_24h"),
        "updated_at": stamp.isoformat() if stamp is not None else None,
        "age_seconds": max(0.0, (pd.Timestamp.now(tz="UTC") - stamp).total_seconds()) if stamp is not None else None,
        "stale": stale,
        "url": f"{NERKHARA_BASE}/latest/{rate_id}.json",
        "history_url": f"{NERKHARA_BASE}/history/{rate_id}.json",
        "attribution": "NerkhAra",
        "unit_note": "NerkhAra documents IRT as toman (10 rial = 1 toman).",
    }


def _nerkhara_history(rate_id: str, days_back: int) -> pd.DataFrame:
    payload = _cached(
        f"nerkhara-history-{rate_id}",
        lambda: _get_json(f"{NERKHARA_BASE}/history/{rate_id}.json"),
    )
    points = payload.get("points") if isinstance(payload, dict) else None
    if not isinstance(points, list) or not points:
        raise ValueError(f"NerkhAra has no daily history for {rate_id}")
    rows = []
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            continue
        stamp = _timestamp(point[0])
        try:
            price = float(point[1])
        except (TypeError, ValueError):
            continue
        if stamp is None or price <= 0:
            continue
        rows.append({"date": stamp, "open": price, "high": price, "low": price,
                     "close": price, "volume": 0.0})
    frame = pd.DataFrame(rows)
    if frame.empty:
        raise ValueError(f"NerkhAra history for {rate_id} has no valid rows")
    frame = frame.sort_values("date").drop_duplicates("date", keep="last")
    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=max(1, int(days_back)))
    frame = frame.loc[frame["date"] >= cutoff].reset_index(drop=True)
    frame.attrs.update({
        "provider": "NerkhAra daily reference series",
        "quote_unit": "toman",
        "source_resolution": "daily_reference",
        "attribution": "NerkhAra",
        "historical_point_definition": payload.get("point", "one published daily reference"),
    })
    return frame


def _bitpin_usdt_ticker() -> dict[str, Any]:
    payload = _cached("bitpin-public-tickers", lambda: _get_json(BITPIN_TICKERS_URL))
    rows = payload.get("results") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("Bitpin ticker payload is not a list")
    row = next((item for item in rows if isinstance(item, dict)
                and str(item.get("symbol", "")).upper() in {"USDT_IRT", "USDT_TMN"}), None)
    if not row:
        raise ValueError("Bitpin public ticker has no USDT/IRT market")
    price = float(row.get("price") or 0.0)
    stamp_value = row.get("timestamp")
    stamp = _timestamp(float(stamp_value)) if stamp_value is not None else None
    if price <= 0 or stamp is None:
        raise ValueError("Bitpin USDT/IRT ticker has invalid price or exchange timestamp")
    age = max(0.0, (pd.Timestamp.now(tz="UTC") - stamp).total_seconds())
    return {
        "id": "usdt",
        "price": price,
        "unit": "تومان",
        "provider": "Bitpin public market ticker",
        "updated_at": stamp.isoformat(),
        "age_seconds": age,
        "stale": not _is_fresh(stamp),
        "change_pct": row.get("daily_change_price"),
        "low_24h": row.get("low"),
        "high_24h": row.get("high"),
        "url": BITPIN_TICKERS_URL,
        "attribution": "Bitpin",
        "unit_note": "USDT/IRT ticker; normalized to toman and cross-checked against NerkhAra.",
    }


def _tabloo_usd_snapshot() -> dict[str, Any]:
    payload = _cached("tabloo-popular", lambda: _get_json(TABLOO_POPULAR_URL))
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Tabloo popular.json has no data list")
    row = next((item for item in rows if isinstance(item, dict)
                and str(item.get("symbol", "")).upper() == "USD_IRR_FREE"), None)
    if not row:
        raise ValueError("Tabloo has no USD_IRR_FREE item")
    price = float(row.get("price") or 0.0)
    stamp = _timestamp(row.get("timestamp") or row.get("checked_at"))
    if price <= 0 or stamp is None:
        raise ValueError("Tabloo USD quote has invalid price or timestamp")
    age = max(0.0, (pd.Timestamp.now(tz="UTC") - stamp).total_seconds())
    return {
        "id": "usd",
        "price": price,
        "unit": "تومان",
        "provider": "Tabloo / TGJU snapshot",
        "updated_at": stamp.isoformat(),
        "age_seconds": age,
        "stale": bool(row.get("stale")) or not _is_fresh(stamp),
        "change_pct": row.get("change_pct"),
        "low_24h": row.get("low"),
        "high_24h": row.get("high"),
        "url": TABLOO_POPULAR_URL,
        "attribution": str(row.get("source") or "TGJU"),
        "unit_note": "USD_IRR_FREE local free-market reference, shown in toman.",
    }


def _append_spot_reference(frame: pd.DataFrame, quote: dict[str, Any]) -> pd.DataFrame:
    if frame is None or frame.empty:
        stamp = _timestamp(quote.get("updated_at"))
        if stamp is None:
            raise ValueError("No dated quote to build FX snapshot")
        value = float(quote["price"])
        return pd.DataFrame([{"date": stamp, "open": value, "high": value,
                              "low": value, "close": value, "volume": 0.0}])
    stamp = _timestamp(quote.get("updated_at"))
    if stamp is None:
        return frame
    value = float(quote["price"])
    date_key = stamp.floor("D")
    frame = frame.copy()
    if not frame.empty and pd.to_datetime(frame["date"].iloc[-1], utc=True).floor("D") == date_key:
        idx = frame.index[-1]
        frame.loc[idx, "close"] = value
        frame.loc[idx, "high"] = max(float(frame.loc[idx, "high"]), value)
        frame.loc[idx, "low"] = min(float(frame.loc[idx, "low"]), value)
    else:
        frame.loc[len(frame)] = {"date": stamp, "open": value, "high": value,
                                 "low": value, "close": value, "volume": 0.0}
    return frame.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)


def latest_iran_fx_quotes() -> dict[str, Any]:
    """Return fresh current Iranian free-market USD and Tether quotes with provenance."""
    quotes: dict[str, dict[str, Any]] = {}
    provider_status: list[dict[str, Any]] = []

    try:
        usd_primary = _nerkhara_latest("usd")
    except Exception as exc:
        usd_primary = None
        provider_status.append({"id": "nerkhara-usd", "name": "NerkhAra · دلار آزاد",
                                "status": "failed", "error": f"{type(exc).__name__}: {exc}"[:260]})
    try:
        usd_secondary = _tabloo_usd_snapshot()
    except Exception as exc:
        usd_secondary = None
        provider_status.append({"id": "tabloo-usd", "name": "Tabloo / TGJU · دلار آزاد",
                                "status": "failed", "error": f"{type(exc).__name__}: {exc}"[:260]})

    usd_candidates = [x for x in (usd_primary, usd_secondary) if x and not x["stale"]]
    if usd_candidates:
        selected = usd_primary if usd_primary in usd_candidates else usd_candidates[0]
        selected = dict(selected)
        if len(usd_candidates) > 1:
            other = usd_candidates[1] if usd_candidates[0]["provider"] == selected["provider"] else usd_candidates[0]
            divergence = abs(selected["price"] - other["price"]) / selected["price"] * 100.0
            selected["cross_source_divergence_pct"] = round(divergence, 3)
            selected["cross_checked_by"] = other["provider"]
            selected["cross_check_ok"] = divergence <= 5.0
        quotes["usd"] = selected

    try:
        usdt_primary = _nerkhara_latest("usdt")
    except Exception as exc:
        usdt_primary = None
        provider_status.append({"id": "nerkhara-usdt", "name": "NerkhAra · تتر",
                                "status": "failed", "error": f"{type(exc).__name__}: {exc}"[:260]})
    try:
        usdt_secondary = _bitpin_usdt_ticker()
    except Exception as exc:
        usdt_secondary = None
        provider_status.append({"id": "bitpin-usdt", "name": "Bitpin · تتر",
                                "status": "failed", "error": f"{type(exc).__name__}: {exc}"[:260]})

    usdt_candidates = [x for x in (usdt_primary, usdt_secondary) if x and not x["stale"]]
    if usdt_candidates:
        selected = usdt_primary if usdt_primary in usdt_candidates else usdt_candidates[0]
        selected = dict(selected)
        if len(usdt_candidates) > 1:
            other = usdt_candidates[1] if usdt_candidates[0]["provider"] == selected["provider"] else usdt_candidates[0]
            divergence = abs(selected["price"] - other["price"]) / selected["price"] * 100.0
            selected["cross_source_divergence_pct"] = round(divergence, 3)
            selected["cross_checked_by"] = other["provider"]
            selected["cross_check_ok"] = divergence <= MAX_CROSS_SOURCE_DIVERGENCE_PCT
            if divergence > MAX_CROSS_SOURCE_DIVERGENCE_PCT and usdt_primary and not usdt_primary["stale"]:
                selected["quality_warning"] = "اختلاف غیرعادی دو منبع؛ مظنهٔ تجمیعی نمایش داده می‌شود اما برای تبدیل حساس تأیید ثانویه لازم است."
        quotes["usdt"] = selected

    for key, quote in quotes.items():
        provider_status.append({
            "id": f"iran-fx-{key}",
            "name": "دلار آزاد" if key == "usd" else "تتر",
            "status": "connected" if not quote.get("stale") else "stale",
            "markets_ok": 1,
            "markets_total": 1,
            "api_key_required": False,
            "provider": quote.get("provider"),
            "cross_checked_by": quote.get("cross_checked_by"),
            "cross_source_divergence_pct": quote.get("cross_source_divergence_pct"),
            "errors": [],
        })

    return {
        "quotes": quotes,
        "providers": provider_status,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def fetch_iran_fx_history(rate_id: str, days_back: int = 180) -> pd.DataFrame:
    """Daily reference history, upgraded with a fresh exchange snapshot where safe."""
    if rate_id not in {"usd", "usdt"}:
        raise ValueError("rate_id must be 'usd' or 'usdt'")
    history_error = None
    try:
        frame = _nerkhara_history(rate_id, days_back)
    except Exception as exc:
        history_error = exc
        frame = pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])
    fx = latest_iran_fx_quotes()
    quote = fx["quotes"].get(rate_id)
    if frame.empty and (not quote or quote.get("stale")):
        raise RuntimeError(
            f"No usable {rate_id.upper()}/IRT data from NerkhAra or its live fallback; "
            f"history_error={type(history_error).__name__}: {history_error}"
        )
    if quote and not quote.get("stale"):
        if rate_id == "usd" and quote.get("provider") not in {"NerkhAra", "Tabloo / TGJU snapshot"}:
            quote = None
        if quote and rate_id == "usdt" and quote.get("cross_source_divergence_pct") is not None:
            if quote["cross_source_divergence_pct"] > MAX_CROSS_SOURCE_DIVERGENCE_PCT and quote.get("provider") == "Bitpin public market ticker":
                quote = None
        if quote:
            frame = _append_spot_reference(frame, quote)
    if history_error is not None and frame.shape[0] == 1:
        provider_label = f"{quote.get('provider')} · live snapshot only"
        resolution = "single_live_snapshot"
    elif quote:
        provider_label = f"NerkhAra daily history + live cross-check: {quote.get('provider')}"
        resolution = "daily_reference"
    else:
        provider_label = "NerkhAra daily reference history · no fresh live cross-check"
        resolution = "daily_reference"
    frame.attrs.update({
        "provider": provider_label,
        "latest_provider": quote.get("provider") if quote else None,
        "quote_unit": "toman",
        "source_resolution": resolution,
        "rate_id": rate_id,
        "latest_quote": quote,
        "history_error": f"{type(history_error).__name__}: {history_error}" if history_error else None,
    })
    return frame



MAX_INTRADAY_QUOTE_AGE_SECONDS = 3 * 60 * 60


def fetch_usdt_irt_intraday(days_back: int = 180) -> pd.DataFrame:
    """Fetch point-in-time hourly USDT/IRT candles from Bitpin's public API.

    The hourly feed is separate from NerkhAra's daily reference series. Never
    substitute daily average points into an hourly cross-market alignment.
    This function fails closed when the newest exchange candle is too old.
    """
    days = max(1, min(int(days_back), 180))
    now = pd.Timestamp.now(tz="UTC")
    end_seconds = int(now.timestamp())
    start_seconds = end_seconds - days * 86400
    url = (
        "https://api.bitpin.org/api/v1/mkt/candles/"
        f"?symbol=USDT_IRT&res=1h&from={start_seconds}&to={end_seconds}"
    )
    payload = _get_json(url)
    rows = payload.get("results") if isinstance(payload, dict) else payload
    if not isinstance(rows, list) or not rows:
        raise ValueError("Bitpin returned no hourly USDT/IRT candles")

    parsed = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        stamp = _timestamp(item.get("ts") or item.get("time") or item.get("timestamp"))
        if stamp is None:
            continue
        if stamp < pd.Timestamp(start_seconds, unit="s", tz="UTC") or stamp > now + pd.Timedelta(minutes=5):
            continue
        try:
            opened = float(item.get("open"))
            high = float(item.get("high"))
            low = float(item.get("low"))
            close = float(item.get("close"))
            volume = float(item.get("volume") or 0.0)
        except (TypeError, ValueError):
            continue
        if min(opened, high, low, close) <= 0 or volume < 0:
            continue
        if high < max(opened, close) or low > min(opened, close):
            continue
        parsed.append({
            "date": stamp,
            "open": opened,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        })

    frame = pd.DataFrame(parsed)
    if frame.empty:
        raise ValueError("Bitpin hourly USDT/IRT response contained no valid candles")
    frame = frame.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    latest = pd.to_datetime(frame["date"].iloc[-1], utc=True)
    age = max(0.0, (now - latest).total_seconds())
    if age > MAX_INTRADAY_QUOTE_AGE_SECONDS:
        raise RuntimeError(
            f"Bitpin hourly USDT/IRT candles are stale: newest={latest.isoformat()}, "
            f"age_seconds={int(age)}"
        )
    frame.attrs.update({
        "provider": "Bitpin public USDT/IRT hourly candles",
        "quote_unit": "toman",
        "source_resolution": "1h",
        "latest_quote": {
            "price": float(frame["close"].iloc[-1]),
            "updated_at": latest.isoformat(),
            "age_seconds": age,
            "stale": False,
            "provider": "Bitpin",
            "symbol": "USDT_IRT",
        },
    })
    return frame

def fetch_usdt_irr_history(days_back: int = 180) -> pd.DataFrame:
    """Convenience wrapper used by the NOVA analysis pipeline."""
    return fetch_iran_fx_history("usdt", days_back=days_back)


def fetch_usd_irr_history(days_back: int = 180) -> pd.DataFrame:
    """Daily free-market USD/IRT (toman) reference series."""
    return fetch_iran_fx_history("usd", days_back=days_back)
