"""Point-in-time event study engine for NOVA research.

Events are joined to the latest market bar available at ``available_at`` and
forward returns are measured only from bars strictly after the event anchor.
This module is intentionally descriptive; it does not manufacture a trading
signal from sample statistics alone.
"""
from __future__ import annotations
import math
from dataclasses import dataclass, asdict
import numpy as np
import pandas as pd

@dataclass
class EventStudyResult:
    event_count: int
    matched_count: int
    horizon_bars: dict
    mean_return_pct: dict
    median_return_pct: dict
    win_rate: dict
    ci95_mean_pct: dict
    insufficient: dict

    def as_dict(self):
        return asdict(self)


def run_event_study(events, market: pd.DataFrame, *, horizons=(1, 4, 24), event_time_key="event_time", available_time_key="available_at") -> EventStudyResult:
    if market is None or market.empty or "date" not in market.columns or "close" not in market.columns:
        raise ValueError("market requires date and close columns")
    px = market[["date", "close"]].copy()
    px["date"] = pd.to_datetime(px["date"], utc=True, errors="coerce")
    px["close"] = pd.to_numeric(px["close"], errors="coerce")
    px = px.dropna().sort_values("date").drop_duplicates("date").reset_index(drop=True)
    if px.empty:
        raise ValueError("market has no valid rows")
    hs = tuple(sorted({int(h) for h in horizons if int(h) > 0}))
    returns = {h: [] for h in hs}
    matched = 0
    for event in events or []:
        if not isinstance(event, dict):
            continue
        ts = event.get(available_time_key) or event.get(event_time_key)
        if ts is None:
            continue
        t = pd.Timestamp(ts)
        if t.tzinfo is None:
            t = t.tz_localize("UTC")
        else:
            t = t.tz_convert("UTC")
        eligible = px[px["date"] <= t]
        if eligible.empty:
            continue
        anchor_idx = int(eligible.index[-1])
        anchor = float(px.loc[anchor_idx, "close"])
        matched += 1
        for h in hs:
            idx = anchor_idx + h
            if idx >= len(px):
                continue
            future = float(px.loc[idx, "close"])
            if anchor > 0:
                returns[h].append((future / anchor - 1.0) * 100.0)

    mean_return = {}; median_return = {}; win_rate = {}; ci95 = {}; insufficient = {}
    for h in hs:
        arr = np.asarray(returns[h], dtype=float)
        insufficient[h] = len(arr) < 10
        if arr.size == 0:
            mean_return[h] = median_return[h] = win_rate[h] = ci95[h] = None
            continue
        mean = float(arr.mean()); se = float(arr.std(ddof=1) / math.sqrt(arr.size)) if arr.size > 1 else 0.0
        mean_return[h] = round(mean, 6)
        median_return[h] = round(float(np.median(arr)), 6)
        win_rate[h] = round(float((arr > 0).mean()), 6)
        ci95[h] = [round(mean - 1.96 * se, 6), round(mean + 1.96 * se, 6)]
    return EventStudyResult(
        event_count=len(events or []), matched_count=matched, horizon_bars={h: len(returns[h]) for h in hs},
        mean_return_pct=mean_return, median_return_pct=median_return,
        win_rate=win_rate, ci95_mean_pct=ci95, insufficient=insufficient,
    )
