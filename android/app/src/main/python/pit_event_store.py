"""Append-only point-in-time event store with immutable event identities.

Historical/replay systems must never replace the entire event history when a new
batch arrives. Events are normalized, assigned a stable ``event_id`` when absent,
and atomically upserted by identity. Updates therefore replace only the same
logical event; unrelated historical events remain intact.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile

import pandas as pd

try:
    import fcntl  # Unix deployments; Windows uses the atomic temp+replace path.
except ImportError:  # pragma: no cover
    fcntl = None


_TIME_KEYS = ("published_at", "available_at", "event_time", "ingested_at", "received_at")
_IDENTITY_EXCLUDE = {"event_id", "ingested_at", "received_at", "available_at"}


def _utc_iso(value):
    if value in (None, ""):
        return None
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    return ts.isoformat()


def _stable_event_id(row: dict) -> str:
    identity = {k: v for k, v in row.items() if k not in _IDENTITY_EXCLUDE}
    blob = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(blob).hexdigest()


class PITEventStore:
    """Durable append/upsert store for point-in-time events."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_path = self.path.with_suffix(self.path.suffix + ".lock")

    def _lock(self):
        fh = self._lock_path.open("a+", encoding="utf-8")
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        return fh

    @staticmethod
    def _unlock(fh):
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        fh.close()

    def _load_unlocked(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                raise ValueError("PIT event store root must be a JSON list")
            return [dict(x) for x in data if isinstance(x, dict)]
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"corrupt PIT event store: {self.path}") from exc

    def _atomic_write_unlocked(self, rows: list[dict]) -> None:
        payload = json.dumps(rows, ensure_ascii=False, indent=2, default=str)
        fd, temp_name = tempfile.mkstemp(prefix=self.path.name + ".", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(temp_name, self.path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)

    def write(self, events) -> None:
        """Append new events and upsert only events sharing the same event_id."""
        normalized = []
        for event in events or []:
            row = dict(event)
            for key in _TIME_KEYS:
                if key in row and row[key] not in (None, ""):
                    row[key] = _utc_iso(row[key])
            # Do not infer availability from publication time. Publication and
            # provider availability are different clocks; conflating them can
            # introduce historical look-ahead. Callers that lack availability
            # must explicitly opt into a weaker, non-PIT query mode.
            row["event_id"] = str(row.get("event_id") or _stable_event_id(row))
            normalized.append(row)
        if not normalized:
            return

        lock = self._lock()
        try:
            rows = self._load_unlocked()
            by_id = {str(r.get("event_id")): r for r in rows if r.get("event_id")}
            for row in normalized:
                by_id[row["event_id"]] = row
            merged = list(by_id.values())
            merged.sort(key=lambda x: x.get("available_at") or x.get("published_at") or x.get("event_time") or "")
            self._atomic_write_unlocked(merged)
        finally:
            self._unlock(lock)

    append = write

    def query(self, as_of, *, assets=None, require_available_at: bool = False) -> list[dict]:
        lock = self._lock()
        try:
            rows = self._load_unlocked()
        finally:
            self._unlock(lock)
        cutoff = pd.Timestamp(as_of)
        cutoff = cutoff.tz_localize("UTC") if cutoff.tzinfo is None else cutoff.tz_convert("UTC")
        wanted = {str(a).upper() for a in (assets or [])}
        out = []
        for row in rows:
            available_raw = row.get("available_at")
            if require_available_at and not available_raw:
                continue
            # Missing availability is never inferred in strict PIT mode. Falling back
            # to event/publication time is only allowed for explicitly non-strict queries.
            if not available_raw and require_available_at:
                continue
            if not available_raw:
                available_raw = row.get("published_at") or row.get("event_time")
            if available_raw:
                try:
                    available = pd.Timestamp(available_raw)
                    available = available.tz_localize("UTC") if available.tzinfo is None else available.tz_convert("UTC")
                except Exception:
                    continue
                if available > cutoff:
                    continue
            event_raw = row.get("event_time")
            event_kind = str(row.get("event_kind") or row.get("kind") or "").lower()
            if event_raw:
                try:
                    event_ts = pd.Timestamp(event_raw)
                    event_ts = event_ts.tz_localize("UTC") if event_ts.tzinfo is None else event_ts.tz_convert("UTC")
                    if event_ts > cutoff and event_kind not in {"scheduled", "macro_scheduled", "scheduled_future"}:
                        continue
                except Exception:
                    continue
            row_assets = {str(a).upper() for a in (row.get("assets") or [])}
            if wanted and row_assets and not wanted.intersection(row_assets):
                continue
            out.append(row)
        return sorted(out, key=lambda x: x.get("available_at") or x.get("published_at") or x.get("event_time") or "")
