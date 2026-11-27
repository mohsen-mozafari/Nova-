"""Append-only historical microstructure store for Nobitex book/trade events."""
from __future__ import annotations
import json, hashlib
from pathlib import Path
import pandas as pd

class MicrostructureEventStore:
    def __init__(self, path: str | Path):
        self.path=Path(path); self.path.parent.mkdir(parents=True,exist_ok=True)
    @staticmethod
    def event_id(event: dict)->str:
        body={k:v for k,v in event.items() if k not in {"received_at","ingestion_time"}}
        return hashlib.sha256(json.dumps(body,ensure_ascii=False,sort_keys=True,default=str,separators=(",",":")).encode()).hexdigest()[:40]
    def append(self,event:dict)->str:
        row=dict(event); row.setdefault("event_id",self.event_id(row))
        with self.path.open("a",encoding="utf-8") as f: f.write(json.dumps(row,ensure_ascii=False,default=str,separators=(",",":"))+"\n")
        return row["event_id"]
    def query(self, as_of, *, symbol=None, channel_prefix=None, limit=100000)->pd.DataFrame:
        cutoff=pd.to_datetime(as_of,utc=True,errors="coerce")
        if pd.isna(cutoff): raise ValueError(f"invalid as_of={as_of!r}")
        if not self.path.exists(): return pd.DataFrame()
        rows=[]; seen=set()
        for line in self.path.open("r",encoding="utf-8"):
            try: row=json.loads(line)
            except Exception: continue
            eid=row.get("event_id") or self.event_id(row)
            if eid in seen: continue
            et=pd.to_datetime(row.get("event_time"),utc=True,errors="coerce")
            av=pd.to_datetime(row.get("available_at"),utc=True,errors="coerce")
            if pd.isna(et) or pd.isna(av) or av>cutoff or et>cutoff: continue
            if symbol and str(row.get("symbol") or "").upper()!=str(symbol).upper(): continue
            if channel_prefix and not str(row.get("channel") or "").startswith(channel_prefix): continue
            seen.add(eid); rows.append(row)
            if len(rows)>=limit: break
        return pd.DataFrame(rows)
