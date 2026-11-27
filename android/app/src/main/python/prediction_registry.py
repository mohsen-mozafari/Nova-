"""Prediction lifecycle registry, separate from executed-trade journaling."""
from __future__ import annotations
from datetime import datetime, timezone
import json
import os
import tempfile
import uuid
from pathlib import Path

from runtime_config import STATE_DIR

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

PATH = STATE_DIR / "prediction_registry.json"
LOCK_PATH = PATH.with_suffix(PATH.suffix + ".lock")


def _lock():
    fh = LOCK_PATH.open("a+", encoding="utf-8")
    if fcntl is not None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
    return fh


def _unlock(fh):
    if fcntl is not None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    fh.close()


def _load() -> list[dict]:
    if not PATH.exists():
        return []
    data = json.loads(PATH.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def _save(rows: list[dict]) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=PATH.name + ".", suffix=".tmp", dir=str(PATH.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(rows, ensure_ascii=False, indent=2, default=str))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, PATH)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def create(*, symbol, as_of, horizon_spec, recommendation, probability_up=None,
           probability_profitable=None, decision_id=None, provenance=None, features=None,
           instrument_id=None, model_version=None, feature_schema_version=None,
           cost_model_version=None, calendar_version=None, news_snapshot_hash=None,
           ai_snapshot_hash=None) -> str:
    lock = _lock()
    try:
        rows = _load()
        prediction_id = str(uuid.uuid4())
        rows.append({
            "prediction_id": prediction_id,
            "decision_id": decision_id,
            "symbol": str(symbol),
            "instrument_id": instrument_id or str(symbol),
            "as_of": str(as_of),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "horizon_spec": horizon_spec,
            "recommendation": recommendation,
            "probability_up": probability_up,
            "probability_profitable": probability_profitable,
            "provenance": provenance or {},
            "feature_snapshot": features or {},
            "model_version": model_version,
            "feature_schema_version": feature_schema_version,
            "cost_model_version": cost_model_version,
            "calendar_version": calendar_version,
            "news_snapshot_hash": news_snapshot_hash,
            "ai_snapshot_hash": ai_snapshot_hash,
            "lifecycle": "PREDICTED",
            "outcome": None,
        })
        _save(rows)
        return prediction_id
    finally:
        _unlock(lock)


def resolve(prediction_id: str, outcome: dict) -> bool:
    lock = _lock()
    try:
        rows = _load()
        for row in rows:
            if row.get("prediction_id") == prediction_id:
                if row.get("lifecycle") == "RESOLVED" and row.get("outcome") is not None:
                    return False
                row["outcome"] = dict(outcome)
                row["lifecycle"] = "RESOLVED"
                row["resolved_at"] = datetime.now(timezone.utc).isoformat()
                _save(rows)
                return True
        return False
    finally:
        _unlock(lock)


def list_predictions(*, symbol=None, unresolved_only=False) -> list[dict]:
    lock = _lock()
    try:
        rows = _load()
    finally:
        _unlock(lock)
    if symbol is not None:
        rows = [r for r in rows if r.get("symbol") == symbol]
    if unresolved_only:
        rows = [r for r in rows if not r.get("outcome")]
    return rows
