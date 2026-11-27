"""Append-only research experiment ledger for model/strategy selection governance."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def _canonical_hash(payload: dict) -> str:
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def record_experiment(path: str | Path, *, experiment_id: str, dataset_hash: str, code_version: str,
                      config: dict, candidate: str, train_period: str, validation_period: str,
                      test_period: str, metrics: dict, selection_stage: str = "development",
                      notes: str | None = None) -> dict:
    """Append one immutable experiment record; final test is explicitly tagged locked/report-only."""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "schema_version": 1, "experiment_id": str(experiment_id),
        "dataset_hash": str(dataset_hash), "code_version": str(code_version),
        "config_hash": _canonical_hash(config), "config": config, "candidate": str(candidate),
        "train_period": train_period, "validation_period": validation_period, "test_period": test_period,
        "selection_stage": str(selection_stage), "final_test_locked": str(selection_stage).lower() in {"final_test", "locked_final_test"},
        "metrics": metrics, "notes": notes, "created_at": datetime.now(timezone.utc).isoformat(),
    }
    # The hash represents experiment content, not wall-clock creation time, so
    # replaying the same experiment is deterministically deduplicated.
    rec["record_hash"] = _canonical_hash({k:v for k,v in rec.items() if k not in {"record_hash", "created_at"}})
    rows = []
    if path.exists():
        rows = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            raise ValueError("research ledger root must be a list")
        for existing in rows:
            if str(existing.get("record_hash")) == rec["record_hash"]:
                return existing
    rows.append(rec)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=2, default=str); fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    return rec


def load_ledger(path: str | Path) -> list[dict]:
    path=Path(path)
    if not path.exists(): return []
    rows=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list): raise ValueError("research ledger root must be a list")
    return rows
