"""Economic-event normalization: surprise, magnitude, severity and decay."""
from __future__ import annotations
import math
from datetime import datetime, timezone
import pandas as pd

def normalize_event(event: dict, *, as_of=None) -> dict:
    out=dict(event or {})
    actual=out.get("actual"); forecast=out.get("forecast"); previous=out.get("previous")
    try:
        a=float(actual); f=float(forecast) if forecast is not None else None; p=float(previous) if previous is not None else None
    except (TypeError,ValueError): a=f=p=None
    out["surprise"] = (a-f) if a is not None and f is not None else None
    out["surprise_direction"] = (1 if out["surprise"]>0 else -1 if out["surprise"]<0 else 0) if out["surprise"] is not None else None
    if a is not None and f not in (None,0): out["surprise_pct_vs_forecast"]=(a-f)/abs(f)*100.0
    else: out["surprise_pct_vs_forecast"]=None
    importance=str(out.get("importance",out.get("impact","normal"))).lower()
    out["severity"] = {"critical":1.0,"high":0.8,"major":0.8,"medium":0.5,"normal":0.25,"low":0.15}.get(importance,0.25)
    if as_of is not None:
        try:
            ts=pd.Timestamp(out.get("event_time") or out.get("published_at") or out.get("available_at")); ref=pd.Timestamp(as_of)
            if ts.tzinfo is None: ts=ts.tz_localize("UTC")
            else: ts=ts.tz_convert("UTC")
            if ref.tzinfo is None: ref=ref.tz_localize("UTC")
            else: ref=ref.tz_convert("UTC")
            age=max(0.0,(ref-ts).total_seconds()); half_life=max(3600.0,float(out.get("half_life_seconds",86400.0)))
            out["age_seconds"]=age; out["decay_weight"]=math.exp(-math.log(2.0)*age/half_life)
        except Exception: out["decay_weight"]=None
    return out
