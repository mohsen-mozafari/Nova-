"""Fund/ETF market-vs-NAV features for Iranian listed funds."""
from __future__ import annotations
import math


def premium_discount(market_price: float, nav: float | None) -> float | None:
    if nav is None or float(nav) <= 0 or market_price is None: return None
    return (float(market_price) / float(nav) - 1.0) * 100.0


def liquidity_score(volume: float | None, turnover: float | None = None, spread_bps: float | None = None) -> float:
    vals = []
    if volume is not None: vals.append(min(1.0, math.log1p(max(0.0, float(volume))) / 16.0))
    if turnover is not None: vals.append(min(1.0, math.log1p(max(0.0, float(turnover))) / 20.0))
    if spread_bps is not None: vals.append(max(0.0, 1.0 - min(1.0, float(spread_bps) / 500.0)))
    return float(sum(vals) / len(vals)) if vals else 0.0


def build_metrics(*, market_price, nav=None, volume=None, turnover=None, spread_bps=None, aum=None, inflow=None, outflow=None) -> dict:
    net_flow = None if inflow is None or outflow is None else float(inflow) - float(outflow)
    return {
        "market_price": None if market_price is None else float(market_price),
        "nav": None if nav is None else float(nav),
        "premium_discount_pct": premium_discount(market_price, nav),
        "volume": None if volume is None else float(volume),
        "turnover": None if turnover is None else float(turnover),
        "spread_bps": None if spread_bps is None else float(spread_bps),
        "aum": None if aum is None else float(aum),
        "net_flow": net_flow,
        "liquidity_score": liquidity_score(volume, turnover, spread_bps),
    }


def premium_series_stats(premium_series, lookback: int = 60) -> dict:
    """Point-in-time premium dynamics for listed commodity funds."""
    import numpy as np
    import pandas as pd
    s = pd.to_numeric(pd.Series(premium_series), errors="coerce").dropna()
    if s.empty:
        return {"premium_pct": None, "zscore": None, "velocity": None, "percentile": None, "samples": 0}
    tail = s.tail(max(10, int(lookback)))
    mean = float(tail.mean())
    std = float(tail.std(ddof=0))
    current = float(s.iloc[-1])
    z = (current - mean) / std if std > 0 else 0.0
    percentile = float((tail <= current).mean() * 100.0)
    velocity = float(s.diff().iloc[-1]) if len(s) >= 2 else 0.0
    return {"premium_pct": current, "zscore": z, "velocity": velocity, "percentile": percentile, "samples": int(len(s))}
