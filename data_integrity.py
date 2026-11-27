"""NOVA research/production data-integrity helpers.

This module centralizes controls that must be identical across live, shadow and
historical paths: timeframe-aware freshness, candle-close state, raw payload
archiving, and deterministic source metadata.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd


_TIMEFRAME_SECONDS = {
    "1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800,
    "1h": 3600, "60": 3600, "2h": 7200, "4h": 14400, "240": 14400,
    "6h": 21600, "12h": 43200, "1d": 86400, "D": 86400,
    "1w": 604800, "W": 604800,
}


def timeframe_seconds(timeframe: str | int | None, default: int = 3600) -> int:
    """Return the candle interval in seconds; unknown inputs use ``default``."""
    if timeframe is None:
        return int(default)
    key = str(timeframe).strip()
    if key in _TIMEFRAME_SECONDS:
        return _TIMEFRAME_SECONDS[key]
    if key.isdigit():
        # Nobitex UDF resolutions are minutes.
        return max(60, int(key) * 60)
    if key.lower().endswith("m") and key[:-1].isdigit():
        return int(key[:-1]) * 60
    if key.lower().endswith("h") and key[:-1].isdigit():
        return int(key[:-1]) * 3600
    if key.lower().endswith("d") and key[:-1].isdigit():
        return int(key[:-1]) * 86400
    return int(default)


def max_data_age_seconds(timeframe: str | int | None, *, multiplier: float = 1.5, floor: int = 60) -> int:
    """Maximum acceptable observation age for a live/replay candle."""
    return max(int(floor), int(round(timeframe_seconds(timeframe) * float(multiplier))))


def tolerance_for_timeframe(timeframe: str | int | None, *, multiplier: float = 1.5) -> str:
    """Return a pandas Timedelta string appropriate for cross-market alignment."""
    return f"{max_data_age_seconds(timeframe, multiplier=multiplier)}s"


def candle_close_time(timestamp: Any, timeframe: str | int | None) -> pd.Timestamp:
    ts = pd.Timestamp(timestamp)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    seconds = timeframe_seconds(timeframe)
    epoch = int(ts.timestamp())
    close_epoch = ((epoch // seconds) + 1) * seconds
    return pd.Timestamp(close_epoch, unit="s", tz="UTC")


def is_closed_candle(timestamp: Any, timeframe: str | int | None, *, now: Any = None) -> bool:
    """Whether a candle that starts at ``timestamp`` has fully closed."""
    current = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    if current.tzinfo is None:
        current = current.tz_localize("UTC")
    else:
        current = current.tz_convert("UTC")
    return current >= candle_close_time(timestamp, timeframe)


def annotate_candles(df: pd.DataFrame, *, timeframe: str | int | None, now: Any = None) -> pd.DataFrame:
    out = df.copy()
    if "date" not in out.columns:
        return out
    out["date"] = pd.to_datetime(out["date"], utc=True, errors="coerce")
    out["candle_close_at"] = out["date"].map(lambda x: candle_close_time(x, timeframe) if pd.notna(x) else pd.NaT)
    reference_now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    if reference_now.tzinfo is None:
        reference_now = reference_now.tz_localize("UTC")
    else:
        reference_now = reference_now.tz_convert("UTC")
    out["is_closed_candle"] = out["candle_close_at"].le(reference_now)
    out["data_age_seconds"] = (reference_now - out["date"]).dt.total_seconds()
    return out


def validate_freshness(df: pd.DataFrame, *, as_of: Any = None, max_age_seconds: int | None = None,
                       require_closed: bool = True, timeframe: str | int | None = None) -> tuple[pd.DataFrame, dict]:
    """Return only rows safe for ``as_of`` with strict point-in-time checks.

    Safety contract:
    * future observations (timestamp > as_of) are always rejected;
    * when ``require_closed`` is true, closure must be proven either by an
      existing ``is_closed_candle`` column or by an explicit timeframe;
    * invalid timestamps never silently survive as fresh data.
    """
    out = df.copy()
    if "date" not in out.columns:
        return out, {"ok": False, "reason": "missing_date"}
    now = pd.Timestamp.now(tz="UTC") if as_of is None else pd.Timestamp(as_of)
    if now.tzinfo is None:
        now = now.tz_localize("UTC")
    else:
        now = now.tz_convert("UTC")
    out["date"] = pd.to_datetime(out["date"], utc=True, errors="coerce")
    invalid_ts = int(out["date"].isna().sum())
    out = out[out["date"].notna()].copy()

    # Point-in-time is strict: an observation dated after the decision boundary
    # can never be used, regardless of its nominal age/freshness.
    future_mask = out["date"] > now
    future_rejected = int(future_mask.sum())
    out = out.loc[~future_mask].copy()

    closure_proven = True
    if require_closed:
        if "is_closed_candle" in out.columns:
            closed = out["is_closed_candle"].fillna(False).astype(bool)
            out = out.loc[closed].copy()
        elif timeframe is not None:
            close_at = out["date"].map(lambda x: candle_close_time(x, timeframe))
            out = out.loc[close_at.le(now)].copy()
        else:
            closure_proven = False
            out = out.iloc[0:0].copy()

    age = (now - out["date"]).dt.total_seconds() if len(out) else pd.Series(dtype=float)
    stale_rejected = 0
    if max_age_seconds is not None and len(out):
        stale_mask = age > float(max_age_seconds)
        stale_rejected = int(stale_mask.sum())
        out = out.loc[~stale_mask].copy()
        age = (now - out["date"]).dt.total_seconds() if len(out) else pd.Series(dtype=float)

    return out.reset_index(drop=True), {
        "ok": bool(len(out)) and closure_proven,
        "reason": (
            "ok" if len(out) and closure_proven else
            "missing_closed_candle_proof" if not closure_proven else
            "no_pit_safe_rows"
        ),
        "latest_age_seconds": float(age.min()) if len(age) else None,
        "max_age_seconds": max_age_seconds,
        "rows_kept": int(len(out)),
        "future_rows_rejected": future_rejected,
        "stale_rows_rejected": stale_rejected,
        "invalid_timestamp_rows": invalid_ts,
    }


@dataclass(frozen=True)
class RawRecord:
    source: str
    symbol: str | None
    received_at: str
    event_time: str | None
    payload_sha256: str
    payload: Any
    schema_version: int = 1


class RawMarketDataRecorder:
    """Append-only JSONL recorder for immutable market payloads.

    It is opt-in through the caller so research runs can remain deterministic and
    unit tests do not unexpectedly write to the user's filesystem.
    """
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def append(self, *, source: str, symbol: str | None, payload: Any,
               received_at: Any = None, event_time: Any = None) -> str:
        received = pd.Timestamp.now(tz="UTC") if received_at is None else pd.Timestamp(received_at)
        if received.tzinfo is None:
            received = received.tz_localize("UTC")
        else:
            received = received.tz_convert("UTC")
        event = None
        if event_time is not None:
            event_ts = pd.Timestamp(event_time)
            if event_ts.tzinfo is None:
                event_ts = event_ts.tz_localize("UTC")
            else:
                event_ts = event_ts.tz_convert("UTC")
            event = event_ts.isoformat()
        blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
        digest = hashlib.sha256(blob).hexdigest()
        record = RawRecord(source=str(source), symbol=symbol, received_at=received.isoformat(),
                           event_time=event, payload_sha256=digest, payload=payload)
        day = received.strftime("%Y-%m-%d")
        safe_source = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(source))
        safe_symbol = "GLOBAL" if symbol is None else "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(symbol))
        path = self.root / safe_source / safe_symbol / f"{day}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(record), ensure_ascii=False, sort_keys=True, default=str) + "\n")
        return digest
