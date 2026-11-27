"""Small append-only point-in-time store used by replay/backtest pipelines.

It is deliberately file based so the project remains dependency-light. A later
migration to DuckDB/Parquet can preserve the same event schema.
"""
from __future__ import annotations
import json
from datetime import datetime, timezone
from pathlib import Path
from runtime_config import PIT_DATA_DIR, is_historical_mode, HISTORICAL_REQUIRE_EXPLICIT_TIMESTAMPS


def append_event(kind: str, payload: dict, *, event_time=None, ingestion_time=None, available_at=None, source="unknown", revision=0, event_id=None) -> Path:
    PIT_DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = PIT_DATA_DIR / f"{kind}.jsonl"
    if is_historical_mode() and HISTORICAL_REQUIRE_EXPLICIT_TIMESTAMPS and (event_time is None or available_at is None):
        raise ValueError("Historical ingestion requires explicit event_time and available_at")
    event_time = event_time or datetime.now(timezone.utc).isoformat()
    ingestion_time = ingestion_time or datetime.now(timezone.utc).isoformat()
    available_at = available_at or ingestion_time
    et, at, it = _ts(event_time), _ts(available_at), _ts(ingestion_time)
    if at < et:
        raise ValueError("available_at cannot precede event_time")
    if it < et:
        raise ValueError("ingestion_time cannot precede event_time")
    logical_id = str(event_id or payload.get("event_id") or payload.get("id") or "") or None
    row = {
        "event_id": logical_id,
        "event_time": str(event_time),
        "ingestion_time": str(ingestion_time),
        "available_at": str(available_at),
        "source": str(source),
        "revision": int(revision),
        "payload": payload,
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    return path


def iter_asof(kind: str, as_of, *, latest_revision: bool = True) -> list[dict]:
    path = PIT_DATA_DIR / f"{kind}.jsonl"
    if not path.exists():
        return []
    target = _ts(as_of)
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        available = row.get("available_at", row.get("ingestion_time"))
        if _ts(row["event_time"]) <= target and _ts(available) <= target:
            rows.append(row)
    if not latest_revision:
        return rows
    # Resolve revisions per logical event at the requested point in time.
    # Unidentified rows remain independent records for backward compatibility.
    latest = {}
    anonymous = []
    for row in rows:
        event_id = row.get("event_id")
        if not event_id:
            anonymous.append(row)
            continue
        key = str(event_id)
        prev = latest.get(key)
        if prev is None or (int(row.get("revision", 0)), _ts(row.get("available_at", row.get("ingestion_time")))) > (int(prev.get("revision", 0)), _ts(prev.get("available_at", prev.get("ingestion_time")))):
            latest[key] = row
    resolved = list(latest.values()) + anonymous
    return sorted(resolved, key=lambda r: (_ts(r.get("event_time")), str(r.get("event_id") or "")))


def _ts(value):
    from pandas import Timestamp
    t = Timestamp(value)
    if t.tzinfo is None:
        t = t.tz_localize("UTC")
    return t.tz_convert("UTC")
