"""Strict research-universe contracts and coverage gates for NOVA.

A research report is not valid merely because *some* datasets were downloaded.
This module makes the required universe explicit, validates timestamps/coverage,
and returns a machine-readable gate that callers can fail closed on.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
import json
import math
import pandas as pd


@dataclass(frozen=True)
class DatasetRequirement:
    provider: str
    symbol: str
    resolution: str
    required: bool = True
    min_rows: int = 50
    min_coverage_ratio: float = 0.995


CORE_REQUIREMENTS = (
    DatasetRequirement("nobitex", "BTCUSDT", "60", True, 250),
    DatasetRequirement("nobitex", "BTCIRT", "60", True, 250),
    DatasetRequirement("nobitex", "ETHUSDT", "60", True, 250),
    DatasetRequirement("nobitex", "ETHIRT", "60", True, 250),
    DatasetRequirement("nobitex", "USDTIRT", "60", True, 250),
    DatasetRequirement("tse", "عیار", "1d", True, 120),
    DatasetRequirement("commodity", "سیلور", "1d", True, 120),
    DatasetRequirement("yahoo", "GC=F", "1d", True, 120),
    DatasetRequirement("yahoo", "SI=F", "1d", True, 120),
    DatasetRequirement("yahoo", "DX-Y.NYB", "1d", True, 120),
)


def _key(provider: str, symbol: str, resolution: str) -> str:
    return f"{provider}:{symbol}:{resolution}"


def expected_specs(*, skip_tse: bool = False, skip_global: bool = False) -> list[DatasetRequirement]:
    out = []
    for req in CORE_REQUIREMENTS:
        if skip_tse and req.provider in {"tse", "commodity"}:
            continue
        if skip_global and req.provider == "yahoo":
            continue
        out.append(req)
    return out


def validate_frame(df: pd.DataFrame, req: DatasetRequirement) -> dict:
    out = {
        "key": _key(req.provider, req.symbol, req.resolution),
        "provider": req.provider,
        "symbol": req.symbol,
        "resolution": req.resolution,
        "required": req.required,
        "ok": False,
        "rows": 0,
        "start": None,
        "end": None,
        "duplicate_timestamps": 0,
        "negative_or_zero_prices": 0,
        "coverage_ratio": 0.0,
        "errors": [],
    }
    if df is None or df.empty:
        out["errors"].append("empty_dataset")
        return out
    required = {"date", "open", "high", "low", "close", "volume"}
    missing = sorted(required - set(df.columns))
    if missing:
        out["errors"].append({"missing_columns": missing})
        return out
    d = df.copy()
    d["date"] = pd.to_datetime(d["date"], utc=True, errors="coerce")
    if d["date"].isna().any():
        out["errors"].append("invalid_timestamps")
        return out
    out["rows"] = int(len(d))
    out["duplicate_timestamps"] = int(d["date"].duplicated().sum())
    if out["duplicate_timestamps"]:
        out["errors"].append("duplicate_timestamps")
    for c in ("open", "high", "low", "close", "volume"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    if d[["open", "high", "low", "close"]].isna().any().any():
        out["errors"].append("non_numeric_ohlc")
    out["negative_or_zero_prices"] = int((d[["open", "high", "low", "close"]] <= 0).any(axis=1).sum())
    if out["negative_or_zero_prices"]:
        out["errors"].append("non_positive_prices")
    d = d.sort_values("date").reset_index(drop=True)
    out["start"] = d["date"].iloc[0].isoformat()
    out["end"] = d["date"].iloc[-1].isoformat()
    # Coverage is a hard gate only for 24/7 hourly Nobitex data here. Venue calendars
    # for TSE/IME/global daily series are not interchangeable and should not be
    # penalized by a naive calendar-day denominator. Those venues are validated by
    # row count, timestamp ordering, and provider-specific acquisition manifests.
    if req.provider == "nobitex" and req.resolution in {"60", "1h"} and len(d) >= 2:
        expected_seconds = 3600
        span = max(1.0, (d["date"].iloc[-1] - d["date"].iloc[0]).total_seconds())
        expected = max(1.0, span / expected_seconds) + 1.0
        out["coverage_ratio"] = float(min(1.0, len(d) / expected)) if expected > 0 else 1.0
    else:
        out["coverage_ratio"] = 1.0 if len(d) >= req.min_rows else 0.0
    if len(d) < req.min_rows:
        out["errors"].append(f"too_few_rows<{req.min_rows}")
    if out["coverage_ratio"] < req.min_coverage_ratio:
        out["errors"].append(f"coverage_below_{req.min_coverage_ratio}")
    # Cross-pipeline hardening: the same timestamp-gap policy used by live/paper
    # acquisition is enforced in research manifests too. This prevents a dataset
    # from being accepted merely because its row count looks large while containing
    # silent multi-bar outages.
    if req.provider == "nobitex" and len(d) >= 2:
        gaps = d["date"].diff().dt.total_seconds().dropna()
        if not gaps.empty:
            interval = 3600 if req.resolution in {"60", "1h"} else None
            if interval is not None and float(gaps.max()) > interval * 2.5:
                out["errors"].append("max_gap_exceeds_2.5_intervals")
    out["ok"] = not out["errors"]
    return out




def _file_sha256(path: Path) -> str:
    h = __import__("hashlib").sha256()
    with Path(path).open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def validate_manifest_index(index_path: str | Path, *, requirements: tuple[DatasetRequirement, ...] | list[DatasetRequirement] = CORE_REQUIREMENTS) -> dict:
    p = Path(index_path)
    if not p.exists():
        return {"ok": False, "reason": "manifest_missing", "missing": [asdict(x) for x in requirements], "datasets": []}
    payload = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict):
        records = payload.get("manifests", payload.get("datasets", []))
    else:
        records = []
    by_key = {}
    for rec in records or []:
        by_key[_key(rec.get("provider", ""), rec.get("symbol", ""), str(rec.get("resolution", "")))] = rec
    missing, invalid = [], []
    for req in requirements:
        key = _key(req.provider, req.symbol, req.resolution)
        rec = by_key.get(key)
        if not rec:
            missing.append(key)
            continue
        if str(rec.get("status", "ok")).lower() not in {"ok", "complete", "completed"}:
            invalid.append({"key": key, "reason": "manifest_status_not_ok", "status": rec.get("status")})
            continue
        if int(rec.get("rows", 0) or 0) < req.min_rows:
            invalid.append({"key": key, "reason": "too_few_rows", "rows": rec.get("rows")})
            continue
        coverage = rec.get("coverage_ratio")
        if coverage is not None and float(coverage) < req.min_coverage_ratio:
            invalid.append({"key": key, "reason": "coverage_below_requirement", "coverage_ratio": coverage})
        if int(rec.get("gaps", 0) or 0) > 0 and req.provider == "nobitex":
            invalid.append({"key": key, "reason": "gaps_present", "gaps": rec.get("gaps")})
        artifact = rec.get("artifact_path")
        if artifact:
            ap = Path(artifact)
            if not ap.is_absolute():
                ap = p.parent / ap
            if not ap.exists():
                invalid.append({"key": key, "reason": "artifact_missing", "artifact_path": str(ap)})
            elif rec.get("sha256") and _file_sha256(ap) != str(rec["sha256"]):
                invalid.append({"key": key, "reason": "artifact_hash_mismatch", "artifact_path": artifact})
    return {"ok": not missing and not invalid, "missing": missing, "invalid": invalid, "datasets": records or []}


def validate_acquired_files(output_dir: str | Path, *, requirements: tuple[DatasetRequirement, ...] | list[DatasetRequirement] = CORE_REQUIREMENTS) -> dict:
    root = Path(output_dir)
    findings = []
    for req in requirements:
        candidates = list(root.glob(f"*{req.symbol}*.csv"))
        if not candidates:
            # The acquisition layer may sanitize Persian characters or provider names.
            candidates = list(root.glob("*.csv"))
        matched = None
        for candidate in candidates:
            try:
                if req.symbol == "عیار" and "عيار" in candidate.name:
                    continue
                df = pd.read_csv(candidate, parse_dates=["date"])
                if "close" not in df.columns:
                    continue
                # Prefer exact-ish filename match, otherwise defer to manifest layer.
                if req.symbol in candidate.name or candidate.stem.upper() == req.symbol.upper():
                    matched = candidate
                    break
            except Exception:
                continue
        if matched is None:
            findings.append({"key": _key(req.provider, req.symbol, req.resolution), "ok": False, "error": "file_not_found"})
        else:
            findings.append({**validate_frame(pd.read_csv(matched), req), "path": str(matched)})
    return {"ok": all(x.get("ok", False) for x in findings), "datasets": findings}


def require_valid_universe(gate: dict, *, context: str = "research") -> None:
    if gate.get("ok"):
        return
    raise RuntimeError(f"{context} blocked: research universe is incomplete or invalid: {json.dumps(gate, ensure_ascii=False, sort_keys=True, default=str)}")
