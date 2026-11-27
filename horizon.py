"""Centralized horizon/timeframe semantics.

Prevents the classic bug where ``horizon=5`` means five hourly candles in one
module and five calendar days in another.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(frozen=True)
class HorizonSpec:
    value: int
    unit: str = "days"  # days|hours|candles
    timeframe_minutes: int = 1440

    def __post_init__(self):
        if int(self.value) <= 0:
            raise ValueError("horizon value must be positive")
        if self.unit not in {"days", "hours", "candles"}:
            raise ValueError("horizon unit must be days, hours, or candles")
        if int(self.timeframe_minutes) <= 0:
            raise ValueError("timeframe_minutes must be positive")

    @property
    def candles(self) -> int:
        if self.unit == "candles":
            return int(self.value)
        minutes = int(self.value) * (24 * 60 if self.unit == "days" else 60)
        return max(1, int(round(minutes / self.timeframe_minutes)))

    @property
    def duration(self) -> timedelta:
        if self.unit == "candles":
            return timedelta(minutes=self.candles * self.timeframe_minutes)
        return timedelta(days=self.value) if self.unit == "days" else timedelta(hours=self.value)

    def resolve_at(self, dt: datetime) -> datetime:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc) + self.duration

    def as_dict(self) -> dict:
        return {
            "value": int(self.value),
            "unit": self.unit,
            "timeframe_minutes": int(self.timeframe_minutes),
            "candles": self.candles,
            "duration_seconds": int(self.duration.total_seconds()),
        }

    @classmethod
    def from_days(cls, days: int, timeframe_minutes: int) -> "HorizonSpec":
        return cls(days, "days", timeframe_minutes)

    @classmethod
    def from_candles(cls, candles: int, timeframe_minutes: int) -> "HorizonSpec":
        return cls(candles, "candles", timeframe_minutes)


def infer_timeframe_minutes(dates) -> int | None:
    """Infer a robust bar interval from a pandas-like date series."""
    try:
        import pandas as pd
        ts = pd.to_datetime(dates, utc=True, errors="coerce").dropna().sort_values()
        diffs = ts.diff().dropna().dt.total_seconds().div(60)
        diffs = diffs[diffs > 0]
        if diffs.empty:
            return None
        return max(1, int(round(float(diffs.median()))))
    except Exception:
        return None
