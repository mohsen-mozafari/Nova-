"""Event-risk gate with explicit relevance, novelty and scheduled-event support."""
from __future__ import annotations
from datetime import datetime, timezone
import pandas as pd
from event_intelligence import normalize_event

HIGH_IMPACT = {
    "fomc", "fed", "interest rate decision", "cpi", "inflation", "nfp",
    "nonfarm payroll", "central bank", "rate decision", "sanctions",
    "war", "ceasefire", "default", "major regulation", "etf approval",
    "opec", "ecb", "boj", "ppi", "jobs report", "gdp",
}

def assess_event_risk(headlines=None, scheduled_events=None, as_of=None, *, allow_future_schedule=True) -> dict:
    """Event risk with strict availability timestamps and explicit future-calendar awareness."""
    headlines=headlines or []; scheduled_events=scheduled_events or []; hits=[]
    ref=pd.Timestamp(as_of, tz="UTC") if as_of is not None and pd.Timestamp(as_of).tzinfo is None else (pd.Timestamp(as_of).tz_convert("UTC") if as_of is not None else pd.Timestamp.now(tz="UTC"))
    for item in headlines:
        if isinstance(item,dict):
            avail=item.get("available_at",item.get("published_at",item.get("ingested_at"))); event_time=item.get("event_time",item.get("published_at"));
            if avail is not None:
                av = pd.Timestamp(avail)
                av = av.tz_localize("UTC") if av.tzinfo is None else av.tz_convert("UTC")
                if av > ref: continue
            text=str(item.get("title",item.get("headline",item.get("text","")))); relevance=float(item.get("relevance",1.0) or 0)
            kind="headline"
        else: text=str(item); relevance=1.0; event_time=None; kind="headline"
        low=text.lower(); matched=[k for k in HIGH_IMPACT if k in low]
        if matched: hits.append({"text":text[:240],"matched":matched,"relevance":round(max(0,min(1,relevance)),3),"kind":kind,"event_time":str(event_time) if event_time else None})
    for ev in scheduled_events:
        if isinstance(ev,dict):
            avail=ev.get("available_at",ev.get("published_at")); event_time=ev.get("event_time");
            if avail is not None:
                av = pd.Timestamp(avail)
                av = av.tz_localize("UTC") if av.tzinfo is None else av.tz_convert("UTC")
                if av > ref: continue
            normalized = normalize_event(ev, as_of=ref)
            impact=float(normalized.get("impact",normalized.get("relevance",normalized.get("severity",1.0))) or 0)
            decay=float(normalized.get("decay_weight",1.0) or 1.0)
            impact=max(0.0,min(1.0,impact))*decay
            title=str(normalized.get("title",normalized.get("name",normalized.get("event_name","scheduled event"))))
            if event_time is not None:
                et = pd.Timestamp(event_time)
                et = et.tz_localize("UTC") if et.tzinfo is None else et.tz_convert("UTC")
                future=et > ref
            else:
                future=False
            if future and not allow_future_schedule: continue
        else: impact=1.0; title=str(ev); event_time=None; future=False
        hits.append({"text":title[:240],"matched":["scheduled"],"relevance":round(max(0,min(1,impact)),3),"kind":"scheduled_future" if future else "scheduled","event_time":str(event_time) if event_time else None, "surprise": normalized.get("surprise") if isinstance(normalized,dict) else None, "severity": normalized.get("severity") if isinstance(normalized,dict) else None, "decay_weight": normalized.get("decay_weight") if isinstance(normalized,dict) else None})
    score=min(1.0,sum(0.35*h["relevance"] for h in hits))
    return {"score":round(score,3),"level":"high" if score>=.8 else "elevated" if score>=.4 else "normal","hits":hits[:30],"as_of":ref.isoformat()}
