"""Simple strategy baselines for honest OOS comparison."""
from __future__ import annotations
import numpy as np
import pandas as pd


def _future_net_return(df, horizon: int, cost_bps: float) -> pd.Series:
    c = pd.to_numeric(df["close"], errors="coerce")
    return c.shift(-horizon) / c - 1.0 - cost_bps / 10000.0


def evaluate_baselines(df: pd.DataFrame, horizon: int = 5, cost_bps: float = 20.0) -> dict:
    d = df.copy().reset_index(drop=True)
    future = _future_net_return(d, horizon, cost_bps)
    ret = pd.to_numeric(d["close"], errors="coerce").pct_change().fillna(0.0)
    signals = {
        "always_long": pd.Series(1, index=d.index),
        "always_flat": pd.Series(0, index=d.index),
        "momentum_3": np.sign(ret.rolling(3).sum()).fillna(0.0),
        "ma_10_30": np.sign(pd.to_numeric(d["close"], errors="coerce").rolling(10).mean() - pd.to_numeric(d["close"], errors="coerce").rolling(30).mean()).fillna(0.0),
    }
    out = {}
    for name, sig in signals.items():
        r = (future * sig).dropna()
        out[name] = {
            "samples": int(len(r)),
            "mean_net_return": float(r.mean()) if len(r) else 0.0,
            "win_rate": float((r > 0).mean()) if len(r) else 0.0,
            "max_drawdown": float((r.fillna(0).cumsum() - r.fillna(0).cumsum().cummax()).min()) if len(r) else 0.0,
        }
    return out
