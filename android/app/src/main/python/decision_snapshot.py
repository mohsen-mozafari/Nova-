"""Immutable-ish evidence boundary for live/paper decisions and research replay."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import hashlib, json
from pathlib import Path


def _utc(value):
    import pandas as pd
    t = pd.Timestamp(value)
    if t.tzinfo is None:
        t = t.tz_localize("UTC")
    return t.tz_convert("UTC")


@dataclass(frozen=True)
class DecisionSnapshot:
    decision_timestamp: str
    market_timestamp: str
    data_available_at: str
    symbol: str
    closed_bar: bool = True
    model_version: str | None = None
    cost_model_version: str = "cost_model_v1"

    @classmethod
    def from_timestamps(cls, *, symbol: str, market_timestamp, decision_timestamp=None, data_available_at=None, model_version=None):
        market = _utc(market_timestamp)
        decision = _utc(decision_timestamp or datetime.now(timezone.utc))
        available = _utc(data_available_at or decision)
        if available < market:
            raise ValueError("data_available_at cannot precede market_timestamp")
        if decision < market:
            raise ValueError("decision_timestamp cannot precede market_timestamp")
        return cls(decision.isoformat(), market.isoformat(), available.isoformat(), str(symbol), True, model_version)

    def to_dict(self):
        return asdict(self)

    def hash(self) -> str:
        blob = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(blob.encode()).hexdigest()

# Backward-compatible canonical evidence snapshot API used by trade_journal.
def _canonical_payload(snapshot: dict) -> dict:
    return {k: v for k, v in snapshot.items() if k not in {"sha256", "created_at"}}


def build_snapshot(*, symbol, as_of, market=None, features=None, news=None, decision=None, model=None, execution=None, risk=None, ai=None, provenance=None):
    created = datetime.now(timezone.utc).isoformat()
    data = {
        "symbol": str(symbol), "as_of": _utc(as_of).isoformat(), "created_at": created,
        "market": market or {}, "features": features or {}, "news": news or {},
        "decision": decision or {}, "model": model or {}, "execution": execution or {},
        "risk": risk or {}, "ai": ai or {}, "provenance": provenance or {},
    }
    blob = json.dumps(_canonical_payload(data), sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    data["sha256"] = hashlib.sha256(blob.encode()).hexdigest()
    return data


def save_snapshot(snapshot: dict, directory) -> Path:
    """Persist a content-addressed snapshot without allowing silent overwrite."""
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    sid = str(snapshot.get("sha256", "snapshot"))
    out = path / f"decision_{sid[:24]}.json"
    payload = json.dumps(snapshot, ensure_ascii=False, indent=2, default=str)
    if out.exists():
        existing = out.read_text(encoding="utf-8")
        if existing != payload:
            raise RuntimeError(f"snapshot hash collision or attempted overwrite: {out.name}")
        return out
    tmp = out.with_suffix(out.suffix + f".tmp.{__import__('os').getpid()}")
    tmp.write_text(payload, encoding="utf-8")
    try:
        tmp.replace(out)
    except FileExistsError:
        tmp.unlink(missing_ok=True)
        existing = out.read_text(encoding="utf-8")
        if existing != payload:
            raise RuntimeError(f"snapshot overwrite race detected: {out.name}")
    return out


def verify_snapshot(path) -> bool:
    try:
        p = Path(path)
        data = json.loads(p.read_text(encoding="utf-8"))
        expected = data.get("sha256")
        if not expected:
            return False
        blob = json.dumps(_canonical_payload(data), sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
        return hashlib.sha256(blob.encode()).hexdigest() == expected
    except Exception:
        return False
