"""Research-grade historical data acquisition and dataset building.

The engine is intentionally separate from the live collectors. It:
- downloads point-in-time market history in bounded chunks;
- preserves provider timestamps and acquisition metadata;
- retries transient failures through the project's HTTP helper;
- de-duplicates and validates OHLCV;
- writes raw/normalized CSV plus a manifest with hashes and coverage;
- supports Nobitex, Yahoo Finance and TSE providers already used by V7;
- can build a combined, backward-only aligned dataset without looking ahead.

No live/private trading API is used here.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd
import requests

from http_utils import get_with_retry
from data_fetcher import fetch_tse
from commodity_provider import fetch_silver
from instrument_registry import provider_for, resolve

NOBITEX_UDF = "https://apiv2.nobitex.ir/market/udf/history"


@dataclass
class AcquisitionSpec:
    provider: str
    symbol: str
    start: str
    end: str
    resolution: str = "60"
    to_toman: bool = True
    chunk_days: int = 60
    resume: bool = True
    request_timeout: float = 30
    max_retries: int = 3
    max_bars_per_request: int = 500
    min_coverage_ratio: float = 0.98


@dataclass
class DatasetManifest:
    dataset_id: str
    provider: str
    symbol: str
    requested_start: str
    requested_end: str
    actual_start: str | None
    actual_end: str | None
    rows: int
    frequency: str | None
    source_url: str | None
    acquired_at: str
    sha256: str
    gaps: int
    duplicate_rows_removed: int
    invalid_rows_removed: int
    status: str
    notes: list[str]
    expected_rows: int | None = None
    coverage_ratio: float | None = None
    artifact_path: str | None = None


def _utc(value) -> pd.Timestamp:
    t = pd.Timestamp(value)
    if t.tzinfo is None:
        t = t.tz_localize("UTC")
    return t.tz_convert("UTC")


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _normalize_ohlcv(df: pd.DataFrame) -> tuple[pd.DataFrame, int, int, int, list[str]]:
    if df is None or df.empty:
        return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"]), 0, 0, 0, ["empty"]
    out = df.copy()
    aliases = {str(c).lower(): c for c in out.columns}
    if "date" not in out.columns:
        for candidate in ("datetime", "timestamp", "time"):
            if candidate in aliases:
                out = out.rename(columns={aliases[candidate]: "date"})
                break
    required = ["date", "open", "high", "low", "close", "volume"]
    missing = [c for c in required if c not in out.columns]
    if missing:
        raise ValueError(f"OHLCV columns missing: {missing}")
    out["date"] = pd.to_datetime(out["date"], utc=True, errors="coerce")
    for c in required[1:]:
        out[c] = pd.to_numeric(out[c], errors="coerce")
    before = len(out)
    out = out.dropna(subset=required).copy()
    invalid_mask = (
        (out["open"] <= 0) | (out["high"] <= 0) | (out["low"] <= 0) | (out["close"] <= 0) |
        (out["high"] < out[["open", "close", "low"]].max(axis=1)) |
        (out["low"] > out[["open", "close", "high"]].min(axis=1)) |
        (out["volume"] < 0)
    )
    invalid = int(invalid_mask.sum())
    out = out.loc[~invalid_mask].copy()
    out = out.sort_values("date")
    before_dupes = len(out)
    out = out.drop_duplicates(subset=["date"], keep="last")
    dupes = before_dupes - len(out)
    notes = []
    if before - len(out) - invalid > 0:
        notes.append("rows with unparseable required fields removed")
    out = out.reset_index(drop=True)
    gaps = _count_gaps(out)
    return out, gaps, dupes, invalid, notes


def _count_gaps(df: pd.DataFrame) -> int:
    if len(df) < 3:
        return 0
    d = pd.to_datetime(df["date"], utc=True).sort_values().diff().dropna()
    med = d.median()
    if pd.isna(med) or med <= pd.Timedelta(0):
        return 0
    return int((d > med * 1.5).sum())


def _resolution_seconds(resolution: str) -> int:
    r = str(resolution).strip().lower()
    mapping = {"1": 60, "5": 300, "15": 900, "30": 1800, "60": 3600, "240": 14400, "1d": 86400, "d": 86400}
    if r in mapping:
        return mapping[r]
    if r.isdigit():
        value = int(r)
        if value > 0 and value <= 86400:
            return value * 60
    raise ValueError(f"Unsupported Nobitex resolution: {resolution}")


def fetch_nobitex_range(symbol: str, start, end, resolution: str = "60", *, to_toman: bool = True,
                        chunk_days: int = 60, sleep_seconds: float = 0.05,
                        checkpoint_dir: str | Path | None = None, resume: bool = True,
                        request_timeout: float = 30, max_retries: int = 3) -> pd.DataFrame:
    """Fetch a long Nobitex UDF history by bounded time windows.

    UDF responses are merged by provider candle timestamp. This avoids relying on
    an undocumented maximum range and makes multi-year acquisition resumable.
    """
    start_ts, end_ts = _utc(start), _utc(end)
    if end_ts <= start_ts:
        raise ValueError("end must be after start")
    frames = []
    cur = start_ts
    symbol = symbol.replace("/", "").upper()
    checkpoint_path = None
    completed_until = None
    durable_chunks: list[dict] = []
    if checkpoint_dir is not None:
        checkpoint_dir = Path(checkpoint_dir)
        checkpoint_dir.mkdir(parents=True, exist_ok=True)
        checkpoint_path = checkpoint_dir / f"nobitex_{symbol}_{resolution}.checkpoint.json"
        if resume and checkpoint_path.exists():
            try:
                checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
                completed_until = _utc(checkpoint["completed_until"])
                chunk_records = checkpoint.get("chunks") or []
                # A legacy checkpoint without durable chunk files cannot safely resume;
                # restarting is preferable to silently dropping already-downloaded data.
                restored_until = start_ts
                for rec in chunk_records:
                    cp = checkpoint_dir / str(rec.get("path", ""))
                    if not cp.exists():
                        raise FileNotFoundError(cp)
                    df_chunk = pd.read_csv(cp, parse_dates=["date"])
                    if rec.get("sha256") and _hash_file(cp) != rec["sha256"]:
                        raise ValueError(f"checkpoint chunk hash mismatch: {cp}")
                    frames.append(df_chunk)
                    try:
                        restored_until = max(restored_until, _utc(rec["end"]))
                    except Exception:
                        pass
                if chunk_records:
                    cur = restored_until
                    if completed_until is not None and cur != completed_until:
                        # Never trust a stale/inconsistent checkpoint cursor.
                        cur = min(cur, completed_until)
                    durable_chunks = list(chunk_records)
                else:
                    completed_until = None
            except Exception:
                frames = []
                durable_chunks = []
                completed_until = None
                cur = start_ts
    # Nobitex UDF caps one response at 500 candles. We therefore subdivide
    # every requested window to a safe number of bars and refuse silent
    # under-fetching. ``chunk_days`` remains a user-facing upper bound.
    resolution_seconds = _resolution_seconds(resolution)
    safe_span = pd.Timedelta(seconds=resolution_seconds * 499)
    configured_span = pd.Timedelta(days=int(chunk_days))
    window = min(configured_span, safe_span)
    while cur < end_ts:
        nxt = min(cur + window, end_ts)
        params = {"symbol": symbol, "resolution": str(resolution), "from": int(cur.timestamp()), "to": int(nxt.timestamp())}
        resp = get_with_retry(NOBITEX_UDF, params=params, timeout=float(request_timeout), max_retries=int(max_retries))
        resp.raise_for_status()
        data = resp.json()
        if data.get("s") != "ok":
            raise ValueError(f"Nobitex UDF error for {symbol}: {data.get('s')}")
        n = len(data.get("t", []))
        if n > 500:
            raise ValueError(f"Nobitex returned {n} bars (>500 API contract) for {symbol} {cur}->{nxt}")
        frame = pd.DataFrame({
            "date": pd.to_datetime(data.get("t", []), unit="s", utc=True),
            "open": data.get("o", []), "high": data.get("h", []),
            "low": data.get("l", []), "close": data.get("c", []),
            "volume": data.get("v", [0] * n),
        })
        expected = max(1, int((nxt - cur).total_seconds() // resolution_seconds))
        if n == 0:
            raise ValueError(f"Nobitex returned zero candles for non-empty window {cur}->{nxt}")
        # A response may legitimately be sparse at the very edge of history,
        # but for a modern liquid market a large unexplained deficit is an
        # acquisition defect and must never advance the checkpoint silently.
        coverage = n / expected
        if coverage < 0.80 and (nxt - cur) >= pd.Timedelta(seconds=resolution_seconds * 10):
            raise ValueError(f"Nobitex incomplete window: {n}/{expected} bars ({coverage:.1%}) for {cur}->{nxt}")
        if to_toman and (symbol.endswith("IRT") or symbol.endswith("RLS")):
            frame[["open", "high", "low", "close"]] = frame[["open", "high", "low", "close"]] / 10.0
        # Persist the chunk BEFORE advancing the cursor. This makes resume crash-safe:
        # a completed cursor always has a durable, hash-verified payload behind it.
        if checkpoint_path is not None:
            chunk_name = f"nobitex_{symbol}_{resolution}_{int(cur.timestamp())}_{int(nxt.timestamp())}.csv"
            chunk_path = checkpoint_dir / chunk_name
            tmp_chunk = chunk_path.with_suffix(chunk_path.suffix + f".tmp.{os.getpid()}")
            frame.to_csv(tmp_chunk, index=False)
            with tmp_chunk.open("rb") as fh:
                os.fsync(fh.fileno())
            os.replace(tmp_chunk, chunk_path)
            rec = {"path": chunk_name, "start": cur.isoformat(), "end": nxt.isoformat(),
                   "rows": int(len(frame)), "sha256": _hash_file(chunk_path)}
            durable_chunks.append(rec)
            frames.append(frame)
            cur = nxt
            payload = {"schema_version": 2, "symbol": symbol, "resolution": str(resolution),
                       "requested_start": start_ts.isoformat(), "requested_end": end_ts.isoformat(),
                       "completed_until": cur.isoformat(), "chunks": durable_chunks}
            tmp_cp = checkpoint_path.with_suffix(checkpoint_path.suffix + f".tmp.{os.getpid()}")
            tmp_cp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            with tmp_cp.open("rb") as fh:
                os.fsync(fh.fileno())
            os.replace(tmp_cp, checkpoint_path)
        else:
            frames.append(frame)
            cur = nxt
        if sleep_seconds:
            time.sleep(float(sleep_seconds))
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if checkpoint_path is not None and cur >= end_ts:
        try:
            checkpoint_path.unlink()
        except FileNotFoundError:
            pass
    return out


def fetch_yahoo_range(symbol: str, start, end, interval: str = "1d") -> pd.DataFrame:
    try:
        import yfinance as yf
    except ImportError as exc:
        raise ImportError("yfinance is required for Yahoo historical acquisition") from exc
    raw = yf.download(symbol, start=_utc(start).tz_localize(None), end=_utc(end).tz_localize(None), interval=interval,
                      progress=False, auto_adjust=False, threads=False)
    if raw is None or raw.empty:
        return pd.DataFrame()
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = [c[0] for c in raw.columns]
    raw = raw.reset_index()
    raw.columns = [str(c).lower() for c in raw.columns]
    date_col = "datetime" if "datetime" in raw.columns else "date"
    return raw.rename(columns={date_col: "date"})[["date", "open", "high", "low", "close", "volume"]]


def fetch_tse_range(symbol: str, start, end) -> pd.DataFrame:
    df = fetch_tse(symbol)
    if df.empty:
        return df
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"], utc=True, errors="coerce")
    return out[(out["date"] >= _utc(start)) & (out["date"] <= _utc(end))].reset_index(drop=True)


def acquire(spec: AcquisitionSpec, output_dir: str | Path = "data/historical") -> tuple[pd.DataFrame, DatasetManifest, Path]:
    outdir = Path(output_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    provider = spec.provider.lower()
    # Known canonical instruments must use their registered historical provider.
    # This prevents accidental research drift such as routing Iranian Silver through TSE.
    try:
        expected = provider_for(spec.symbol, purpose="historical")
    except KeyError:
        expected = None
    if expected and provider != expected:
        raise ValueError(f"provider mismatch for {spec.symbol}: registry requires {expected}, got {provider}")
    if provider == "nobitex":
        df = fetch_nobitex_range(spec.symbol, spec.start, spec.end, spec.resolution,
                                 to_toman=spec.to_toman, chunk_days=spec.chunk_days,
                                 checkpoint_dir=outdir / "checkpoints", resume=spec.resume,
                                 request_timeout=float(getattr(spec, "request_timeout", 30)), max_retries=int(getattr(spec, "max_retries", 3)))
        source_url = NOBITEX_UDF
    elif provider in {"yahoo", "yfinance"}:
        df = fetch_yahoo_range(spec.symbol, spec.start, spec.end, spec.resolution)
        source_url = "https://finance.yahoo.com/"
    elif provider == "tse":
        # Resolve the TSE namespace explicitly; Silver is never allowed to reach this branch.
        canonical = resolve(spec.symbol)
        if canonical.instrument_id == "SILVER_NOVA":
            raise RuntimeError("Silver is a Bourse-Kala/commodity instrument; TSE fallback is forbidden")
        df = fetch_tse_range(spec.symbol, spec.start, spec.end)
        source_url = "pytse-client/provider"
    elif provider == "commodity":
        canonical = resolve(spec.symbol)
        if canonical.instrument_id != "SILVER_NOVA":
            raise ValueError(f"commodity provider is reserved for authoritative commodity instruments, got {spec.symbol}")
        df = fetch_silver(symbol=canonical.symbol, start=spec.start, end=spec.end, request_timeout=spec.request_timeout, max_retries=spec.max_retries)
        source_url = "configured commodity provider / TRADINGBOT_SILVER_DATA_PATH or TRADINGBOT_SILVER_PROVIDER"
    else:
        raise ValueError(f"Unsupported provider: {spec.provider}")

    df, gaps, dupes, invalid, notes = _normalize_ohlcv(df)
    requested_start, requested_end = _utc(spec.start), _utc(spec.end)
    if not df.empty:
        df = df[(df.date >= requested_start) & (df.date <= requested_end)].reset_index(drop=True)
    acquired_at = pd.Timestamp.now(tz="UTC").isoformat()
    dataset_id = hashlib.sha256(f"{provider}|{spec.symbol}|{requested_start.isoformat()}|{requested_end.isoformat()}|{spec.resolution}".encode()).hexdigest()[:20]
    base = outdir / f"{provider}_{spec.symbol.replace('/','_')}_{dataset_id}"
    csv_path = base.with_suffix(".csv")
    df.to_csv(csv_path, index=False)
    sha = _hash_file(csv_path)
    freq = None
    if len(df) > 2:
        freq = str(pd.to_datetime(df.date).diff().dropna().median())
    expected_rows = None
    coverage_ratio = None
    try:
        if provider == "nobitex":
            step = _resolution_seconds(spec.resolution)
            expected_rows = max(1, int((requested_end - requested_start).total_seconds() // step))
            coverage_ratio = min(1.0, len(df) / expected_rows)
            if coverage_ratio < float(getattr(spec, "min_coverage_ratio", 0.98)):
                notes.append(f"coverage below minimum: {coverage_ratio:.3%} < {float(getattr(spec, 'min_coverage_ratio', 0.98)):.3%}")
    except Exception as exc:
        notes.append(f"coverage calculation unavailable: {exc}")
    status = "ok" if not df.empty else "empty"
    if coverage_ratio is not None and coverage_ratio < float(getattr(spec, "min_coverage_ratio", 0.98)):
        status = "incomplete"
    manifest = DatasetManifest(
        dataset_id=dataset_id, provider=provider, symbol=spec.symbol,
        requested_start=requested_start.isoformat(), requested_end=requested_end.isoformat(),
        actual_start=df.date.iloc[0].isoformat() if not df.empty else None,
        actual_end=df.date.iloc[-1].isoformat() if not df.empty else None,
        rows=len(df), frequency=freq, source_url=source_url, acquired_at=acquired_at,
        sha256=sha, gaps=gaps, duplicate_rows_removed=dupes, invalid_rows_removed=invalid,
        expected_rows=expected_rows, coverage_ratio=coverage_ratio,
        artifact_path=csv_path.name, status=status, notes=notes,
    )
    manifest_path = base.with_suffix(".manifest.json")
    manifest_path.write_text(json.dumps(asdict(manifest), ensure_ascii=False, indent=2), encoding="utf-8")
    return df, manifest, csv_path


def combine_asof(frames: dict[str, pd.DataFrame], *, tolerance: str | None = None) -> pd.DataFrame:
    """Build a backward-only canonical research frame from acquired series."""
    cleaned = {}
    for name, df in frames.items():
        x, *_ = _normalize_ohlcv(df)
        if x.empty:
            continue
        x = x.rename(columns={c: f"{name}_{c}" for c in ["open", "high", "low", "close", "volume"]})
        cleaned[name] = x
    if not cleaned:
        return pd.DataFrame()
    base_name = next(iter(cleaned))
    base = cleaned[base_name].copy()
    for name, right in list(cleaned.items())[1:]:
        base = pd.merge_asof(base.sort_values("date"), right.sort_values("date"), on="date",
                             direction="backward", tolerance=pd.Timedelta(tolerance) if tolerance else None)
    return base


def write_manifest_index(manifests: Iterable[DatasetManifest], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([asdict(m) for m in manifests], ensure_ascii=False, indent=2), encoding="utf-8")
    return path
