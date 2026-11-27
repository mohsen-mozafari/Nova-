"""V13 point-in-time and reproducibility primitives."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import hashlib, json
from pathlib import Path
import pandas as pd

TIME_FIELDS=("event_time","published_at","available_at","ingested_at","ingestion_time","received_at")

def as_utc(value):
    if value is None: return None
    ts=pd.Timestamp(value)
    if ts.tzinfo is None: ts=ts.tz_localize("UTC")
    else: ts=ts.tz_convert("UTC")
    return ts

def validate_pit_frame(df: pd.DataFrame, *, as_of=None, require_available_at=False, require_event_time=False) -> pd.DataFrame:
    out=df.copy()
    if "date" in out.columns:
        out["date"]=pd.to_datetime(out["date"],utc=True,errors="coerce")
    for c in TIME_FIELDS:
        if c in out.columns: out[c]=pd.to_datetime(out[c],utc=True,errors="coerce")
    target=as_utc(as_of) if as_of is not None else None
    if target is not None:
        for c in ("available_at","ingested_at","ingestion_time","received_at"):
            if c in out.columns: out=out[(out[c].isna()) | (out[c] <= target)]
        # Historical event facts are allowed only after their source became available.
        if require_available_at:
            if "available_at" not in out.columns:
                return out.iloc[0:0].copy()
            out=out[out["available_at"].notna() & (out["available_at"] <= target)]
    if require_event_time and "event_time" in out.columns:
        out=out[out["event_time"].notna()]
    return out.reset_index(drop=True)

def atomic_time_bundle(timestamps, max_skew_seconds=120):
    vals=[as_utc(x) for x in timestamps if x is not None and not pd.isna(x)]
    if not vals: return {"ok":False,"skew_seconds":None}
    skew=(max(vals)-min(vals)).total_seconds()
    return {"ok":skew <= max_skew_seconds,"skew_seconds":float(skew),"min_time":min(vals).isoformat(),"max_time":max(vals).isoformat()}

def dataframe_hash(df: pd.DataFrame, columns=None) -> str:
    x=df.copy()
    if columns: x=x[[c for c in columns if c in x.columns]]
    x=x.sort_index(axis=1).reset_index(drop=True)
    blob=x.to_json(orient="split",date_format="iso",double_precision=15).encode()
    return hashlib.sha256(blob).hexdigest()

def stable_object_hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest()

@dataclass(frozen=True)
class DecisionProvenance:
    decision_id: str
    as_of: str
    data_hash: str
    feature_schema_hash: str
    model_versions: dict
    news_hash: str|None=None
    orderbook_hash: str|None=None
    code_version: str="unknown"
    created_at: str=""
    def as_dict(self): return asdict(self)
