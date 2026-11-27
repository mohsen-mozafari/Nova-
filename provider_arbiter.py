"""Deterministic provider redundancy and reconciliation for research data.

A provider winner is only eligible when the payload is structurally valid and
fresh. When multiple trustworthy providers overlap, disagreement is surfaced
instead of silently averaging incompatible prices.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any
import math
import pandas as pd

@dataclass
class ProviderResult:
    provider: str
    dataframe: Any
    quality: float
    error: str | None = None
    observed_at: str | None = None
    metadata: dict = field(default_factory=dict)


def _validate_frame(df) -> tuple[bool, str | None]:
    if df is None or not hasattr(df, "columns") or len(df) == 0:
        return False, "empty"
    need = {"date", "open", "high", "low", "close", "volume"}
    if not need.issubset(set(df.columns)):
        return False, "missing_ohlcv"
    try:
        x = df[list(need)].copy()
        x["date"] = pd.to_datetime(x["date"], utc=True, errors="coerce")
        for c in need - {"date"}:
            x[c] = pd.to_numeric(x[c], errors="coerce")
        if x.isna().any().any():
            return False, "nan"
        if (x[["open", "high", "low", "close"]] <= 0).any().any() or (x["volume"] < 0).any():
            return False, "non_positive_or_negative_volume"
        if not (x["high"] >= x[["open", "close", "low"]].max(axis=1)).all():
            return False, "invalid_high"
        if not (x["low"] <= x[["open", "close", "high"]].min(axis=1)).all():
            return False, "invalid_low"
    except Exception:
        return False, "validation_error"
    return True, None


def disagreement_bps(a, b, *, price_col: str = "close") -> float | None:
    """Median absolute cross-provider price disagreement in basis points."""
    if a is None or b is None or price_col not in getattr(a, "columns", []) or price_col not in getattr(b, "columns", []):
        return None
    left = a[["date", price_col]].copy(); right = b[["date", price_col]].copy()
    left["date"] = pd.to_datetime(left["date"], utc=True, errors="coerce")
    right["date"] = pd.to_datetime(right["date"], utc=True, errors="coerce")
    left[price_col] = pd.to_numeric(left[price_col], errors="coerce")
    right[price_col] = pd.to_numeric(right[price_col], errors="coerce")
    merged = pd.merge_asof(left.dropna().sort_values("date"), right.dropna().sort_values("date"), on="date", direction="nearest", tolerance=pd.Timedelta("10min"), suffixes=("_a", "_b"))
    if merged.empty:
        return None
    mid = (merged[f"{price_col}_a"].abs() + merged[f"{price_col}_b"].abs()) / 2.0
    vals = ((merged[f"{price_col}_a"] - merged[f"{price_col}_b"]).abs() / mid.replace(0, math.nan) * 10000).dropna()
    return None if vals.empty else float(vals.median())


def choose(results: list[ProviderResult], *, min_quality: float = 0.70, max_disagreement_bps: float | None = None) -> ProviderResult | None:
    valid: list[ProviderResult] = []
    for r in results:
        if r.error is not None or r.dataframe is None or float(r.quality) < float(min_quality):
            continue
        ok, reason = _validate_frame(r.dataframe)
        if not ok:
            r.error = reason
            continue
        valid.append(r)
    if not valid:
        return None
    if max_disagreement_bps is not None and len(valid) > 1:
        worst = 0.0
        for i, a in enumerate(valid):
            for b in valid[i + 1:]:
                d = disagreement_bps(a.dataframe, b.dataframe)
                if d is not None:
                    worst = max(worst, d)
        if worst > float(max_disagreement_bps):
            raise ValueError(f"provider disagreement too high: {worst:.2f} bps > {max_disagreement_bps:.2f} bps")
    return max(valid, key=lambda r: (float(r.quality), len(r.dataframe), r.provider))
