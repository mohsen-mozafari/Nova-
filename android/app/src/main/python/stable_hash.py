"""Deterministic hashing helpers used for reproducible research/runtime IDs."""
from __future__ import annotations
import hashlib
import json
from typing import Any


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def sha256_hex(value: Any) -> str:
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
    else:
        raw = canonical_json(value).encode("utf-8") if not isinstance(value, str) else value.encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def stable_int(value: Any, modulo: int | None = None) -> int:
    n = int.from_bytes(hashlib.sha256(str(value).encode("utf-8")).digest()[:8], "big")
    return n if modulo is None else n % int(modulo)
