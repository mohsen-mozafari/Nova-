"""Leak-safe historical decision replay for research validation.

Input rows must be snapshots already restricted to information available at each timestamp.
The engine is deliberately provider-agnostic so historical market/news stores can be plugged in later.
"""
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Callable, Iterable, Any
import pandas as pd

@dataclass
class ReplayResult:
    timestamp: str
    symbol: str
    label: str
    confidence_pct: float
    ensemble_probability: float | None
    expected_net_return_pct: float | None
    success_probability_pct: float | None
    risk_gate: str
    outcome_return_pct: float | None = None
    correct_direction: bool | None = None

class HistoricalReplayEngine:
    def __init__(self, analyzer: Callable[[dict], Any], outcome_fn: Callable[[dict, Any], float | None] | None = None):
        self.analyzer=analyzer
        self.outcome_fn=outcome_fn

    # All time fields that, if in the future relative to the decision, indicate
    # look-ahead leakage. A record is only admissible if EVERY present field is
    # <= decision_time (audit fix, stage-2 issue #2). Checking only
    # ``published_at`` was insufficient: an article published at 09:00 but only
    # ingested/available to the system at 12:00 must NOT be visible to a 10:00
    # decision.
    _PIT_TIME_FIELDS = ("event_time", "published_at", "available_at", "ingested_at", "ingestion_time")

    @classmethod
    def _assert_record_pit_safe(cls, record: dict, decision_ts, context: str):
        if not isinstance(record, dict):
            return
        for field in cls._PIT_TIME_FIELDS:
            val = record.get(field)
            if val in (None, ""):
                continue
            parsed = pd.to_datetime(val, utc=True, errors="coerce")
            if pd.isna(parsed):
                raise ValueError(f"{context}: unparseable {field}={val!r}")
            if parsed > decision_ts:
                raise ValueError(
                    f"{context}: {field} ({parsed.isoformat()}) is after decision "
                    f"time ({decision_ts.isoformat()}): point-in-time leakage"
                )

    @classmethod
    def _validate_snapshot(cls, snapshot: dict):
        ts=snapshot.get("timestamp")
        if ts is None: raise ValueError("snapshot requires timestamp")
        decision_ts=pd.to_datetime(ts, utc=True, errors="coerce")
        if pd.isna(decision_ts): raise ValueError(f"snapshot has unparseable timestamp: {ts!r}")
        if "symbol" not in snapshot: raise ValueError("snapshot requires symbol")
        if snapshot.get("future_information"):
            raise ValueError("future_information is forbidden in historical replay snapshots")
        # News / events / macro / any list of timestamped records are all validated.
        for bucket in ("news", "events", "scheduled_events", "macro", "records"):
            for item in snapshot.get(bucket, []) or []:
                cls._assert_record_pit_safe(item, decision_ts, f"{bucket} item")
        # A market snapshot may itself carry an observation timestamp.
        market = snapshot.get("market_snapshot") or snapshot.get("market")
        if isinstance(market, dict):
            cls._assert_record_pit_safe(market, decision_ts, "market_snapshot")

    def run(self, snapshots: Iterable[dict]) -> list[dict]:
        # Activate the process-wide historical guard for the whole replay so any
        # accidental live Gemini/Google-Search call inside the analyzer raises
        # instead of leaking present-day information (stage-2 issue #3).
        from runtime_config import historical_mode
        with historical_mode():
            return self._run_locked(snapshots)

    def _run_locked(self, snapshots: Iterable[dict]) -> list[dict]:
        results=[]
        for snap in snapshots:
            self._validate_snapshot(snap)
            decision=self.analyzer(snap)
            label=getattr(decision,"label",str(decision))
            row=ReplayResult(
                timestamp=pd.to_datetime(snap["timestamp"],utc=True).isoformat(),
                symbol=snap["symbol"],
                label=label,
                confidence_pct=float(getattr(decision,"confidence_pct",0.0)),
                ensemble_probability=getattr(decision,"ensemble_probability",None),
                expected_net_return_pct=getattr(decision,"expected_net_return_pct",None),
                success_probability_pct=getattr(decision,"success_probability_pct",None),
                risk_gate=str(getattr(decision,"risk_gate","blocked")),
            )
            if self.outcome_fn:
                row.outcome_return_pct=self.outcome_fn(snap,decision)
                if row.outcome_return_pct is not None:
                    if label=="خرید": row.correct_direction=row.outcome_return_pct>0
                    elif label=="فروش": row.correct_direction=row.outcome_return_pct<0
                    else: row.correct_direction=None
            results.append(asdict(row))
        return results

    @staticmethod
    def summarize(results: list[dict]) -> dict:
        resolved=[r for r in results if r.get("correct_direction") is not None]
        correct=sum(bool(r["correct_direction"]) for r in resolved)
        return {"samples":len(results),"resolved":len(resolved),"directional_accuracy":None if not resolved else round(correct/len(resolved),4),"passed_gates":sum(r.get("risk_gate")=="passed" for r in results)}
