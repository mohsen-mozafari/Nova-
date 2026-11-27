"""Lightweight, deterministic market-regime detector used by research and live inference."""
from __future__ import annotations

import numpy as np
import pandas as pd


def detect_regime(df: pd.DataFrame) -> dict:
    if df is None or len(df) < 30 or "close" not in df.columns:
        return {"label": "unknown", "confidence": 0.0, "features": {}}
    close = pd.to_numeric(df["close"], errors="coerce").dropna()
    ret = close.pct_change().dropna()
    if len(close) < 30 or len(ret) < 20:
        return {"label": "unknown", "confidence": 0.0, "features": {}}
    fast = close.ewm(span=10, adjust=False).mean().iloc[-1]
    slow = close.ewm(span=30, adjust=False).mean().iloc[-1]
    vol = float(ret.tail(20).std())
    vol_long = float(ret.tail(min(100, len(ret))).std()) or 1e-12
    vol_ratio = vol / vol_long
    slope = float((close.tail(20).iloc[-1] / close.tail(20).iloc[0]) - 1.0)
    z = abs(slope) / max(vol * np.sqrt(20), 1e-9)
    if vol_ratio >= 1.8:
        label = "high_volatility"
    elif abs(slope) < 0.8 * vol * np.sqrt(20):
        label = "sideways"
    elif fast > slow and slope > 0:
        label = "trend_up"
    elif fast < slow and slope < 0:
        label = "trend_down"
    else:
        label = "transition"
    conf = float(np.clip(0.45 + 0.12 * z + 0.08 * abs(np.log(max(vol_ratio, 1e-6))), 0.0, 0.99))
    return {
        "label": label,
        "confidence": round(conf, 4),
        "features": {
            "trend_20": round(slope, 6),
            "fast_slow_gap": round((fast / slow) - 1.0, 6),
            "volatility_ratio": round(vol_ratio, 4),
            "trend_strength_z": round(z, 4),
        },
    }
