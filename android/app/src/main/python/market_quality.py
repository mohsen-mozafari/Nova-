"""Market data quality scoring helpers."""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import math
import pandas as pd

# Small provider clock skew is tolerated; anything further in the future is invalid.
FUTURE_TIMESTAMP_TOLERANCE_SECONDS = 60.0


@dataclass
class DataQuality:
    freshness: float = 1.0
    completeness: float = 1.0
    timestamp_quality: float = 1.0
    cross_market_consistency: float = 1.0
    source_health: float = 1.0
    sample_size: int = 0
    score: float = 1.0
    timestamp_status: str = "unverified"
    future_skew_seconds: float = 0.0

    def as_dict(self):
        return asdict(self)


def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, float(x)))


def evaluate_ohlcv_quality(df, max_age_hours=72.0, market="unknown", as_of=None):
    if df is None or df.empty:
        return DataQuality(0, 0, 0, 0, 0, 0, 0, timestamp_status="empty")

    required = ["date", "open", "high", "low", "close", "volume"]
    completeness = sum(c in df.columns for c in required) / len(required)
    if completeness < 1:
        return DataQuality(
            completeness=completeness,
            timestamp_quality=0,
            cross_market_consistency=0,
            source_health=.5,
            sample_size=len(df),
            score=round(completeness * .5, 3),
            timestamp_status="required_columns_missing",
        )

    d = df.copy()
    d["date"] = pd.to_datetime(d["date"], utc=True, errors="coerce")
    n = d[["open", "high", "low", "close", "volume"]].apply(pd.to_numeric, errors="coerce")
    finite = n.map(lambda x: math.isfinite(float(x)))
    numeric_ok = n.notna().all(axis=1) & finite.all(axis=1)
    completeness *= float(numeric_ok.mean())
    ts_ok = float(d["date"].notna().mean())

    timestamp_status = "invalid_timestamp"
    future_skew_seconds = 0.0
    if d["date"].notna().any():
        # Use the maximum timestamp, not the final row: provider frames may be unsorted.
        last = d["date"].dropna().max().to_pydatetime()
        # Freshness is evaluated against the decision moment during historical replay.
        if as_of is not None:
            parsed_as_of = pd.to_datetime(as_of, utc=True, errors="coerce")
            if pd.isna(parsed_as_of):
                now = datetime.now(timezone.utc)
            else:
                now = parsed_as_of.to_pydatetime()
        else:
            try:
                from runtime_config import is_historical_mode
                now = last if is_historical_mode() else datetime.now(timezone.utc)
            except Exception:
                now = datetime.now(timezone.utc)

        future_skew_seconds = max(0.0, (last - now).total_seconds())
        if future_skew_seconds > FUTURE_TIMESTAMP_TOLERANCE_SECONDS:
            return DataQuality(
                freshness=0.0,
                completeness=round(completeness, 3),
                timestamp_quality=0.0,
                cross_market_consistency=0.0,
                source_health=0.0,
                sample_size=int(len(d)),
                score=0.0,
                timestamp_status="future_dated",
                future_skew_seconds=round(future_skew_seconds, 3),
            )

        timestamp_status = (
            "within_clock_skew_tolerance" if future_skew_seconds > 0 else "valid"
        )
        age_hours = max(0.0, (now - last).total_seconds() / 3600.0)
        from market_calendar import market_is_open, freshness_limit_hours
        limit = max_age_hours if market_is_open(market, now) else max(max_age_hours, 72.0)
        limit = freshness_limit_hours(market, limit) if market_is_open(market, now) else limit
        freshness = clamp(1.0 - age_hours / limit)
    else:
        freshness = 0.0

    sane = (
        (n["high"] >= n[["open", "close"]].max(axis=1))
        & (n["low"] <= n[["open", "close"]].min(axis=1))
        & (n["high"] >= n["low"])
        & (n["close"] > 0)
    )
    valid_dates = d["date"].dropna()
    monotonic = (
        float((valid_dates.diff().dt.total_seconds().dropna() > 0).mean())
        if len(valid_dates) > 1 else 1.0
    )
    uniqueness = float(valid_dates.nunique() / max(1, len(valid_dates)))
    timestamp_quality = ts_ok * monotonic * uniqueness
    consistency = float(sane.mean())
    health = 1.0 if consistency > .995 else .7 if consistency > .98 else .35
    score = clamp(
        .30 * freshness
        + .20 * completeness
        + .15 * timestamp_quality
        + .20 * consistency
        + .15 * health
    )
    return DataQuality(
        round(freshness, 3),
        round(completeness, 3),
        round(timestamp_quality, 3),
        round(consistency, 3),
        round(health, 3),
        int(len(d)),
        round(score, 3),
        timestamp_status=timestamp_status,
        future_skew_seconds=round(future_skew_seconds, 3),
    )
