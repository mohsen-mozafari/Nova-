"""Canonical point-in-time observation contract for NOVA data exchange."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from datetime import datetime, timezone

@dataclass(frozen=True)
class ObservationMeta:
    instrument_id: str
    provider: str
    venue: str
    event_time: str
    available_at: str
    ingested_at: str
    timeframe: str | None = None
    price_unit: str | None = None
    currency: str | None = None
    source_version: str | None = None
    payload_hash: str | None = None
    quality: float | None = None

    def to_dict(self): return asdict(self)

def utc_iso(value=None):
    dt=datetime.now(timezone.utc) if value is None else (value if isinstance(value,datetime) else datetime.fromisoformat(str(value).replace("Z","+00:00")))
    if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()

def instrument_id(base: str, venue: str, quote: str | None = None) -> str:
    parts=[str(base).upper(),str(venue).upper()]
    if quote: parts.append(str(quote).upper())
    return "_".join(parts)
