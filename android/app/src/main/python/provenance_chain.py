"""Deterministic provenance hashes for NOVA evidence-to-decision replay."""
from __future__ import annotations
PROVENANCE_SCHEMA_VERSION=2
import hashlib
import json


def canonical_hash(value) -> str:
    blob = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(blob).hexdigest()


def build_chain(*, raw=None, pit=None, features=None, model=None, ai=None, risk=None, decision=None, extra=None) -> dict:
    payloads = {
        "raw": raw or {}, "pit": pit or {}, "features": features or {}, "model": model or {},
        "ai": ai or {}, "risk": risk or {}, "decision": decision or {},
    }
    hashes = {name: canonical_hash(value) for name, value in payloads.items()}
    chain = {}
    previous = None
    for name in ("raw", "pit", "features", "model", "ai", "risk", "decision"):
        chain[name] = canonical_hash({"stage": name, "payload_hash": hashes[name], "parent_hash": previous})
        previous = chain[name]
    return {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "payload_hashes": hashes,
        "chain_hashes": chain,
        "root_hash": chain["decision"],
        "extra": extra or {},
    }
