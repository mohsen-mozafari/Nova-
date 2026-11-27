"""Authoritative commodity-market provider abstraction.

Silver is intentionally fail-closed until an explicitly configured provider is
available. The provider contract requires real timestamps and OHLCV; it never
uses global silver futures as a fake substitute for the Iranian instrument.
"""
from __future__ import annotations
import importlib
import os
from typing import Callable
import pandas as pd


def _normalize(df):
    if df is None or df.empty: raise ValueError("commodity provider returned no data")
    out=df.copy(); out.columns=[str(c).lower() for c in out.columns]
    aliases={"datetime":"date","timestamp":"date","last":"close","qty":"volume"}
    out=out.rename(columns={k:v for k,v in aliases.items() if k in out.columns and v not in out.columns})
    need=["date","open","high","low","close","volume"]
    missing=[c for c in need if c not in out.columns]
    if missing: raise ValueError(f"commodity data missing columns: {missing}")
    out["date"]=pd.to_datetime(out["date"],utc=True,errors="coerce")
    for c in need[1:]: out[c]=pd.to_numeric(out[c],errors="coerce")
    out=out.dropna(subset=need).sort_values("date").drop_duplicates("date").reset_index(drop=True)
    if out.empty: raise ValueError("commodity provider returned no valid timestamped rows")
    if not (out["high"] >= out[["open","close"]].max(axis=1)).all(): raise ValueError("invalid OHLC: high below open/close")
    if not (out["low"] <= out[["open","close"]].min(axis=1)).all(): raise ValueError("invalid OHLC: low above open/close")
    return out


def _load_plugin(spec: str) -> Callable | None:
    module_name, sep, func_name = str(spec).partition(":")
    if not sep or not module_name or not func_name: return None
    module = importlib.import_module(module_name)
    fn = getattr(module, func_name, None)
    return fn if callable(fn) else None


def fetch_silver(symbol="سیلور", *, provider="auto", **kwargs):
    """Fetch Iranian silver instrument data from an explicit authoritative provider.

    Supported configuration:
      * ``TRADINGBOT_SILVER_DATA_PATH`` -> immutable CSV/Parquet research source.
      * ``TRADINGBOT_SILVER_PROVIDER=package.module:function`` -> live/history plugin.
    No automatic fallback to SI=F/yfinance/TSE is permitted.
    """
    path=os.environ.get("TRADINGBOT_SILVER_DATA_PATH")
    if path:
        p=os.path.abspath(path)
        if not os.path.exists(p): raise FileNotFoundError(p)
        return _normalize(pd.read_parquet(p) if p.lower().endswith((".parquet",".pq")) else pd.read_csv(p))
    spec=os.environ.get("TRADINGBOT_SILVER_PROVIDER")
    if spec:
        fn=_load_plugin(spec)
        if fn is None: raise RuntimeError(f"invalid silver provider plugin: {spec}")
        return _normalize(fn(symbol=symbol, **kwargs))
    # `سیلور` is the Iranian exchange-traded Silver fund (SILV). Its secondary-
    # market OHLCV is available through TSETMC; this is the local instrument,
    # not a substitution with global SI=F. Preserve NAV when available.
    if str(symbol).strip() in {"سیلور", "SILVER", "SILV"}:
        try:
            from data_fetcher import fetch_tse_fund
            return _normalize(fetch_tse_fund("سیلور"))
        except Exception as exc:
            raise RuntimeError(
                "Silver fund provider unavailable: TSETMC/pytse-client could not load `سیلور`. "
                "Install/configure pytse-client or set TRADINGBOT_SILVER_PROVIDER / TRADINGBOT_SILVER_DATA_PATH."
            ) from exc
    raise RuntimeError("No authoritative Iranian silver provider configured; refusing to substitute global silver prices.")
