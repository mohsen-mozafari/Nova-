"""Point-in-time macro-event calendar utilities.

The module is intentionally provider-agnostic. Callers can feed events from a
CSV/JSON/API archive. Live provider integration is optional and never used in
historical mode.
"""
from __future__ import annotations
import pandas as pd
from runtime_config import is_historical_mode

REQUIRED = {"event_time", "available_at", "event_name"}


def normalize_events(events) -> pd.DataFrame:
    df = pd.DataFrame(events).copy() if not isinstance(events, pd.DataFrame) else events.copy()
    if df.empty: return pd.DataFrame(columns=sorted(REQUIRED))
    missing = REQUIRED - set(df.columns)
    if missing: raise ValueError(f"macro events missing required columns: {sorted(missing)}")
    for c in ("event_time", "available_at"):
        df[c] = pd.to_datetime(df[c], utc=True, errors="coerce")
    df = df.dropna(subset=["event_time", "available_at", "event_name"])
    if is_historical_mode():
        # Historical consumers must never silently use un-timestamped present-day data.
        if (df["available_at"] > df["event_time"] + pd.Timedelta(days=3650)).any():
            raise ValueError("macro availability timestamps are implausibly detached from event time")
    return df.sort_values(["available_at", "event_time"]).reset_index(drop=True)


def events_asof(events, as_of, *, window_hours: float = 24.0, include_future_scheduled: bool = False) -> pd.DataFrame:
    df = normalize_events(events)
    target = pd.Timestamp(as_of, tz="UTC") if pd.Timestamp(as_of).tzinfo is None else pd.Timestamp(as_of).tz_convert("UTC")
    mask = (df["available_at"] <= target) & ((df["event_time"] <= target) | include_future_scheduled) & ((df["event_time"] - target).abs() <= pd.Timedelta(hours=window_hours))
    return df.loc[mask].copy()


def fetch_live_events(*, url=None, timeout=10, headers=None):
    """Fetch a live macro calendar from an explicitly configured JSON provider.

    The provider must return either a list of event objects or ``{"events": [...]}``.
    No historical/backtest caller should use this function; live provider data is
    never substituted into PIT replay. Each record is stamped with retrieval time
    and must contain ``event_time`` + ``available_at`` after normalization.
    """
    import os
    import requests
    from runtime_config import is_historical_mode
    if is_historical_mode():
        raise RuntimeError("live macro calendar is disabled in historical mode; use PIT events")
    endpoint = url or os.environ.get("TRADINGBOT_MACRO_CALENDAR_URL")
    if not endpoint:
        raise RuntimeError("TRADINGBOT_MACRO_CALENDAR_URL is not configured")
    resp = requests.get(endpoint, headers=headers or {"User-Agent": "NOVA/15"}, timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()
    rows = payload.get("events") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("macro calendar provider must return a JSON list or {events:[...]}")
    now = pd.Timestamp.now(tz="UTC")
    enriched=[]
    for row in rows:
        if not isinstance(row, dict):
            continue
        x=dict(row)
        x.setdefault("available_at", now.isoformat())
        x.setdefault("source_url", endpoint)
        x.setdefault("provider_fetched_at", now.isoformat())
        enriched.append(x)
    out = normalize_events(enriched)
    out.attrs.update({"live": True, "source_url": endpoint, "fetched_at": now.isoformat()})
    return out
