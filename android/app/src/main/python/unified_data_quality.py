"""Unified data-quality gates shared by live, paper and research pipelines."""
from __future__ import annotations
from dataclasses import dataclass, asdict
import pandas as pd
import numpy as np

@dataclass(frozen=True)
class QualityPolicy:
    provider: str
    resolution: str
    min_rows: int = 50
    min_coverage: float = 0.995
    max_gap_factor: float = 2.5
    require_monotonic: bool = True

def validate_ohlcv(df: pd.DataFrame, policy: QualityPolicy) -> dict:
    out={"ok":False,"provider":policy.provider,"resolution":policy.resolution,"rows":0,"coverage_ratio":0.0,"max_gap_seconds":None,"errors":[]}
    if df is None or df.empty:
        out["errors"]=["empty_dataset"]; return out
    need={"date","open","high","low","close","volume"}
    missing=sorted(need-set(df.columns))
    if missing:
        out["errors"].append({"missing_columns":missing}); return out
    d=df.copy(); d["date"]=pd.to_datetime(d["date"],utc=True,errors="coerce")
    if d["date"].isna().any(): out["errors"].append("invalid_timestamps")
    d=d.sort_values("date").reset_index(drop=True); out["rows"]=int(len(d))
    if policy.require_monotonic and not d["date"].is_monotonic_increasing: out["errors"].append("non_monotonic_timestamps")
    if d["date"].duplicated().any(): out["errors"].append("duplicate_timestamps")
    px=d[["open","high","low","close"]].apply(pd.to_numeric,errors="coerce")
    if px.isna().any().any(): out["errors"].append("non_numeric_ohlc")
    if (px<=0).any().any(): out["errors"].append("non_positive_prices")
    for c in ["high","low"]: pass
    if len(d)>=2:
        gaps=d["date"].diff().dt.total_seconds().dropna()
        max_gap=float(gaps.max()) if not gaps.empty else 0.0
        out["max_gap_seconds"]=max_gap
        expected = {"60":3600.0,"1h":3600.0,"1d":86400.0}.get(str(policy.resolution))
        if expected and max_gap > expected*policy.max_gap_factor:
            out["errors"].append(f"gap>{policy.max_gap_factor}x_interval")
        if expected:
            span=max(1.0,(d["date"].iloc[-1]-d["date"].iloc[0]).total_seconds())
            expected_rows=span/expected+1.0
            out["coverage_ratio"]=float(min(1.0,len(d)/max(1.0,expected_rows)))
        else: out["coverage_ratio"]=1.0 if len(d)>=policy.min_rows else 0.0
    else: out["coverage_ratio"]=0.0
    if len(d)<policy.min_rows: out["errors"].append(f"too_few_rows<{policy.min_rows}")
    if out["coverage_ratio"] < policy.min_coverage: out["errors"].append(f"coverage_below_{policy.min_coverage}")
    out["ok"]=not out["errors"]; return out
