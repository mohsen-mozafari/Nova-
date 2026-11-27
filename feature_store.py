"""Research-grade feature snapshots with explicit point-in-time metadata."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import hashlib, json
import pandas as pd

@dataclass(frozen=True)
class FeatureRecord:
    name: str
    value: float | None
    feature_time: str
    available_at: str
    source: str = "unknown"
    quality: float = 1.0
    version: str = "1"

    @property
    def age_seconds(self) -> float:
        a = pd.Timestamp(self.available_at).tz_convert("UTC")
        # In historical mode, wall-clock age is meaningless (it would report a
        # 2025 feature as ~1 year old against a 2026 clock). Age is only a
        # live-freshness signal, so historical mode returns 0 (neutral).
        try:
            from runtime_config import is_historical_mode
            if is_historical_mode():
                return 0.0
        except Exception:
            pass
        t = pd.Timestamp.now(tz="UTC")
        return max(0.0, (t - a).total_seconds())

    def as_dict(self):
        d = asdict(self); d["age_seconds"] = round(self.age_seconds, 3); return d


def feature_schema_hash(columns) -> str:
    return hashlib.sha256("|".join(map(str, columns)).encode()).hexdigest()[:32]


def align_asof(left: pd.DataFrame, right: pd.DataFrame, *, on="date", tolerance=None, suffix="_ext") -> pd.DataFrame:
    """Backward-only alignment. Future rows in `right` can never enter `left`."""
    l = left.copy(); r = right.copy()
    l[on] = pd.to_datetime(l[on], utc=True, errors="coerce")
    r[on] = pd.to_datetime(r[on], utc=True, errors="coerce")
    l = l.dropna(subset=[on]).sort_values(on); r = r.dropna(subset=[on]).sort_values(on)
    return pd.merge_asof(l, r, on=on, direction="backward", tolerance=tolerance, suffixes=("", suffix))


def point_in_time_features(df: pd.DataFrame, feature_cols: list[str], source: str = "derived") -> pd.DataFrame:
    """Attach explicit feature timestamps/ages to a frame without changing values."""
    out = df.copy()
    if "date" not in out.columns: return out
    out["date"] = pd.to_datetime(out["date"], utc=True, errors="coerce")
    for c in feature_cols:
        out[f"{c}__feature_time"] = out["date"]
        out[f"{c}__source"] = source
    return out
