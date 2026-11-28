"""Authoritative provider for Iranian gold/silver funds.

The default silver source is the local Iranian SILVER fund history from TSETMC.
Custom CSV/Parquet data and provider plugins may override it. Global SI=F
futures are never substituted for the local fund's own traded price.
"""
from __future__ import annotations

import importlib
import os
from typing import Callable

import pandas as pd


def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize OHLCV and discard isolated corrupt bars, not the whole series."""
    if df is None or df.empty:
        raise ValueError("commodity provider returned no data")

    out = df.copy()
    out.columns = [str(column).lower() for column in out.columns]
    aliases = {"datetime": "date", "timestamp": "date", "last": "close", "qty": "volume"}
    out = out.rename(columns={
        source: target for source, target in aliases.items()
        if source in out.columns and target not in out.columns
    })

    required = ["date", "open", "high", "low", "close", "volume"]
    missing = [column for column in required if column not in out.columns]
    if missing:
        raise ValueError(f"commodity data missing columns: {missing}")

    out["date"] = pd.to_datetime(out["date"], utc=True, errors="coerce")
    for column in required[1:]:
        out[column] = pd.to_numeric(out[column], errors="coerce")

    out = (
        out.dropna(subset=required)
        .sort_values("date")
        .drop_duplicates("date")
        .reset_index(drop=True)
    )
    if out.empty:
        raise ValueError("commodity provider returned no valid timestamped rows")

    body_high = out[["open", "close"]].max(axis=1)
    body_low = out[["open", "close"]].min(axis=1)
    valid_ohlc = (
        out[["open", "high", "low", "close"]].gt(0).all(axis=1)
        & out["high"].ge(body_high)
        & out["low"].le(body_low)
        & out["high"].ge(out["low"])
        & out["volume"].ge(0)
    )
    rejected_rows = int((~valid_ohlc).sum())
    if rejected_rows:
        out = out.loc[valid_ohlc].reset_index(drop=True)
    if out.empty:
        raise ValueError(
            f"commodity provider returned no valid OHLCV bars "
            f"(rejected {rejected_rows} malformed rows)"
        )

    # Keep an auditable count for diagnostics/tests without altering OHLCV.
    out.attrs["rejected_invalid_ohlc_rows"] = rejected_rows
    return out


def _load_plugin(spec: str) -> Callable | None:
    module_name, separator, function_name = str(spec).partition(":")
    if not separator or not module_name or not function_name:
        return None
    module = importlib.import_module(module_name)
    function = getattr(module, function_name, None)
    return function if callable(function) else None


def fetch_silver(symbol: str = "سیلور", *, provider: str = "auto", **kwargs) -> pd.DataFrame:
    """Fetch the Iranian silver fund; never replace it with global silver futures.

    Supported overrides:
      * TRADINGBOT_SILVER_DATA_PATH -> CSV/Parquet history.
      * TRADINGBOT_SILVER_PROVIDER=package.module:function -> provider plugin.

    With no override, TSETMC is the authoritative local-fund source.
    """
    path = os.environ.get("TRADINGBOT_SILVER_DATA_PATH")
    if path:
        resolved_path = os.path.abspath(path)
        if not os.path.exists(resolved_path):
            raise FileNotFoundError(resolved_path)
        frame = (
            pd.read_parquet(resolved_path)
            if resolved_path.lower().endswith((".parquet", ".pq"))
            else pd.read_csv(resolved_path)
        )
        return _normalize(frame)

    plugin_spec = os.environ.get("TRADINGBOT_SILVER_PROVIDER")
    if plugin_spec:
        function = _load_plugin(plugin_spec)
        if function is None:
            raise RuntimeError(f"invalid silver provider plugin: {plugin_spec}")
        return _normalize(function(symbol=symbol, **kwargs))

    if str(symbol).strip() in {"سیلور", "SILVER", "SILV"}:
        try:
            from data_fetcher import fetch_tse_fund
            return _normalize(fetch_tse_fund("سیلور"))
        except Exception as exc:
            raise RuntimeError(
                "Silver fund provider unavailable via TSETMC: "
                f"{type(exc).__name__}: {exc}. "
                "Check the TSETMC connection and local fund OHLCV data."
            ) from exc

    raise RuntimeError(
        "No authoritative Iranian silver provider configured; "
        "refusing to substitute global silver prices."
    )
