"""Minimal human-auditable lock for NOVA final research tests."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from market_research_framework import ResearchConfig


def config_hash(cfg: ResearchConfig) -> str:
    payload = json.dumps(asdict(cfg), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def create_lock(path: str | Path, *, dataset_hash: str, cfg: ResearchConfig, strategy: str, dataset_end: str) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        raise FileExistsError(f"research lock already exists: {p}")
    payload = {
        "schema_version": 1,
        "dataset_hash": dataset_hash,
        "config_hash": config_hash(cfg),
        "strategy": strategy,
        "final_test_bars": cfg.final_test_bars,
        "dataset_end": dataset_end,
        "status": "LOCKED_UNSCORED",
    }
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def read_lock(path: str | Path) -> dict:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(p)
    data = json.loads(p.read_text(encoding="utf-8"))
    if data.get("status") not in {"LOCKED_UNSCORED", "SCORED"}:
        raise ValueError("invalid research lock status")
    return data


def assert_matches(lock: dict, *, dataset_hash: str, cfg: ResearchConfig, strategy: str) -> None:
    if lock.get("dataset_hash") != dataset_hash:
        raise ValueError("locked final test dataset hash does not match current dataset")
    if lock.get("config_hash") != config_hash(cfg):
        raise ValueError("locked final test config does not match current config")
    if lock.get("strategy") != strategy:
        raise ValueError("locked final test strategy does not match current strategy")
    if lock.get("status") == "SCORED":
        raise RuntimeError("final test is already marked as scored; create a new lock for a new experiment")
