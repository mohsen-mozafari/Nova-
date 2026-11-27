"""Ablation harness: prove every data layer adds value on the same OOS block."""
from __future__ import annotations
import pandas as pd


def run_ablation(base_df: pd.DataFrame, feature_sets: dict[str, list[str]], evaluator) -> dict:
    if not isinstance(base_df, pd.DataFrame) or base_df.empty:
        raise ValueError("base_df must be a non-empty DataFrame")
    ordered = base_df.copy()
    if "date" in ordered.columns:
        ordered["date"] = pd.to_datetime(ordered["date"], utc=True, errors="coerce")
        if ordered["date"].isna().any(): raise ValueError("ablation base_df contains invalid timestamps")
        ordered = ordered.sort_values("date").reset_index(drop=True)
    results = {}
    common_index = ordered.index.copy()
    for name, cols in feature_sets.items():
        missing = [c for c in cols if c not in base_df.columns]
        if missing: results[name] = {"status":"skipped", "missing":missing}; continue
        subset = ordered.loc[common_index, list(dict.fromkeys(cols + [c for c in ("date","close","future_return") if c in ordered.columns]))].copy()
        result = evaluator(subset)
        results[name] = {"status":"ok","samples":len(subset),"result":result}
    return results
