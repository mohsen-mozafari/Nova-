"""Deterministic, point-in-time full-stack research replay.

This is the research reference path: it consumes only historical artifacts and
never invokes live market/news/AI endpoints. It produces decision-ready evidence
bundles, model diagnostics, execution-cost estimates and outcome hooks at each
replay point.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
import json
import hashlib
import numpy as np
import pandas as pd

from data_fetcher import build_cross_market_features, align_time_series
from data_integrity import tolerance_for_timeframe
from multi_factor import analyze_crypto
from probability_scorer import ProbabilityScorer
from cost_model import estimate_round_trip_cost
from dataset_contract import DatasetRequirement


@dataclass(frozen=True)
class ReplayPoint:
    as_of: str
    symbol: str
    action: str
    factor_score: float
    probability_up: float | None
    probability_long_profitable: float | None
    probability_exit_profitable: float | None
    expected_cost_bps: float | None
    evidence_quality: float
    model_health: str
    snapshot_hash: str
    decision_contract: str
    decision_id: str | None
    risk_gate: str | None
    decision_confidence_pct: float | None


class FullStackReplay:
    def __init__(self, frames: dict[str, pd.DataFrame], *, timeframe: str | int = "60", symbol: str = "BTC", horizon: int = 24):
        self.frames = {k: self._normalize(v) for k, v in frames.items()}
        self.timeframe = timeframe
        self.symbol = symbol.upper()
        self.horizon = int(horizon)

    @staticmethod
    def _normalize(df: pd.DataFrame) -> pd.DataFrame:
        out = df.copy()
        out["date"] = pd.to_datetime(out["date"], utc=True, errors="coerce")
        out = out.dropna(subset=["date"]).sort_values("date").drop_duplicates("date").reset_index(drop=True)
        for c in ("open", "high", "low", "close", "volume"):
            if c in out.columns:
                out[c] = pd.to_numeric(out[c], errors="coerce")
        return out

    def _snapshot_hash(self, payload: dict) -> str:
        blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()

    def _action(self, p_up: float | None, factor: float) -> str:
        # Compatibility fallback for minimal test doubles only. Real replay paths
        # should use the same DecisionEngine contract as live/paper.
        if p_up is None:
            return "NO_ACTION"
        if p_up >= 0.58 and factor > 0:
            return "LONG_ENTRY"
        if p_up <= 0.42 and factor < 0:
            return "LONG_EXIT"
        return "NO_ACTION"

    @staticmethod
    def _decision_contract(report, probability_meta, *, factor_score: float):
        from decision_engine import make_final_decision
        meta = dict(probability_meta or {})
        meta.setdefault("fitted", bool(meta))
        meta.setdefault("production_eligible", False)
        meta.setdefault("champion_version", meta.get("model_version"))
        meta.setdefault("calibrated", bool(meta.get("calibrated", False)))
        report.symbol = getattr(report, "symbol", None) or str(getattr(report, "name", None) or "REPLAY")
        report.time_horizon = getattr(report, "time_horizon", "") or ""
        report.final_score = factor_score
        report.probability_up = meta.get("probability_up")
        report.data_quality = float(getattr(report, "data_quality", 1.0) or 1.0)
        report.metadata = dict(getattr(report, "metadata", {}) or {})
        report.metadata["probability_model"] = meta
        report.metadata.setdefault("event_risk", {"score": 0.0, "level": "normal", "hits": []})
        report.metadata["decision_mode"] = "research"
        report.metadata["production_mode"] = False
        decision = make_final_decision(report, {}, decision_mode="research")
        return ("LONG_ENTRY" if decision.action_type == "LONG_ENTRY" else
                "LONG_EXIT" if decision.action_type == "LONG_EXIT" else "NO_ACTION", decision)

    def replay(self, *, start=None, end=None, every_n_bars: int = 1, min_history: int = 250) -> dict:
        key_local = f"{self.symbol}IRT"
        key_usdt = f"{self.symbol}USDT"
        required = [key_local, key_usdt, "USDTIRT", "ETHUSDT", "ETHIRT", "BTCUSDT", "BTCIRT"]
        required = list(dict.fromkeys(required))
        missing = [k for k in required if k not in self.frames]
        if missing:
            raise ValueError(f"full-stack replay missing frames: {missing}")
        local = self.frames[key_local]
        dates = pd.to_datetime(local["date"], utc=True)
        if start is not None:
            dates = dates[dates >= pd.Timestamp(start, tz="UTC")]
        if end is not None:
            dates = dates[dates <= pd.Timestamp(end, tz="UTC")]
        points = dates[::max(1, int(every_n_bars))]
        rows = []
        for ts in points:
            history_local = local[local["date"] <= ts].copy()
            if len(history_local) < min_history:
                continue
            usdt = self.frames[key_usdt]
            fx = self.frames["USDTIRT"]
            history_usdt = usdt[usdt["date"] <= ts].copy()
            history_fx = fx[fx["date"] <= ts].copy()
            if len(history_usdt) < min_history or len(history_fx) < min_history:
                continue
            # Cross-market alignment is PIT/backward only and timeframe-aware.
            # Every cross-market series is mandatory. Never substitute another
            # asset's history (e.g. BTC -> ETH); that creates semantically false
            # features while still allowing the replay to run.
            cross_inputs = {
                "BTCUSDT": self.frames["BTCUSDT"].loc[lambda d: d["date"] <= ts].copy(),
                "BTCIRT": self.frames["BTCIRT"].loc[lambda d: d["date"] <= ts].copy(),
                "ETHUSDT": self.frames["ETHUSDT"].loc[lambda d: d["date"] <= ts].copy(),
                "ETHIRT": self.frames["ETHIRT"].loc[lambda d: d["date"] <= ts].copy(),
                "USDTIRT": history_fx,
            }
            cross = build_cross_market_features(cross_inputs, timeframe=self.timeframe)
            cross = cross[cross["date"] <= ts].copy()
            # Never align time-series features positionally (tail/reset_index).
            # Cross-market evidence is attached below with backward as-of matching
            # against the actual decision timestamps.
            extras = None
            report = analyze_crypto(
                f"{self.symbol}/Nobitex", history_usdt, use_news=False,
                local_df=history_local, usdt_irt_df=history_fx,
                as_of=ts, horizon_days=max(1, self.horizon // 24),
            )
            p_up = None
            probability_meta = {}
            model_health = "research_factor_only"
            # Prefer the immutable champion artifact used by the live inference
            # path. Only when no champion is available do we fall back to a
            # deterministic local fit for research diagnostics.
            try:
                from model_registry import score_champion_latest
                aligned_extra = None
                if not cross.empty:
                    left = history_usdt[["date"]].copy()
                    left["date"] = pd.to_datetime(left["date"], utc=True, errors="coerce")
                    right = cross.copy()
                    right["date"] = pd.to_datetime(right["date"], utc=True, errors="coerce")
                    aligned = pd.merge_asof(
                        left.sort_values("date"), right.sort_values("date"),
                        on="date", direction="backward",
                        tolerance=tolerance_for_timeframe(self.timeframe),
                    )
                    aligned_extra = aligned[[c for c in aligned.columns if c != "date"]].reset_index(drop=True)
                champion = score_champion_latest(self.symbol, self.horizon, history_usdt, extra_features=aligned_extra, as_of=ts)
                if champion:
                    p_up = float(champion["probability_up"])
                    probability_meta = champion
                    model_health = "champion"
            except Exception:
                champion = None
            if p_up is None:
                try:
                    scorer = ProbabilityScorer(horizon=self.horizon)
                    fit = scorer.fit(history_local, test_size=0.2, calibrate=True)
                    p_up = float(scorer.score_latest(history_local)["probability_up"])
                    model_health = "calibrated_fallback" if fit.get("calibration_used") else "uncalibrated_fallback"
                except Exception:
                    pass
            factor = float(getattr(report, "final_score", 0.0) or 0.0)
            action, unified_decision = self._decision_contract(report, probability_meta, factor_score=factor)
            cost = estimate_round_trip_cost(self.symbol + "IRT", notional=1.0)
            evidence = {
                "as_of": ts.isoformat(),
                "symbol": self.symbol,
                "market": history_local.iloc[-1].to_dict(),
                "cross": cross.iloc[-1].to_dict() if not cross.empty else {},
                "factor_score": factor,
                "probability_up": p_up,
                "probability_model": {
                    k: probability_meta.get(k) for k in (
                        "model_version", "champion_version", "calibrated",
                        "oos_samples", "oos_brier", "edge_vs_baseline",
                        "probability_long_profitable", "probability_exit_profitable"
                    ) if k in probability_meta
                },
                "cost": cost,
                "decision_contract": "DecisionEngine" if unified_decision is not None else "compatibility_fallback",
                "decision_id": getattr(unified_decision, "decision_id", None),
                "risk_gate": getattr(unified_decision, "risk_gate", None),
                "decision_confidence_pct": getattr(unified_decision, "confidence_pct", None),
                "mode": "historical_replay",
            }
            rows.append(asdict(ReplayPoint(
                as_of=ts.isoformat(), symbol=self.symbol, action=action,
                factor_score=factor, probability_up=p_up,
                probability_long_profitable=None, probability_exit_profitable=None,
                expected_cost_bps=float(cost["round_trip_bps"]),
                evidence_quality=1.0 if cross.empty is False else 0.75,
                model_health=model_health, snapshot_hash=self._snapshot_hash(evidence),
                decision_contract="DecisionEngine",
                decision_id=getattr(unified_decision, "decision_id", None),
                risk_gate=getattr(unified_decision, "risk_gate", None),
                decision_confidence_pct=getattr(unified_decision, "confidence_pct", None),
            )))
        return {
            "status": "ok",
            "symbol": self.symbol,
            "timeframe": str(self.timeframe),
            "horizon": self.horizon,
            "rows": len(rows),
            "live_external_calls": False,
            "point_in_time": True,
            "future_matching": False,
            "decisions": rows,
        }


def load_csv_map(root: str | Path, symbol_names: dict[str, str]) -> dict[str, pd.DataFrame]:
    root = Path(root)
    out = {}
    for key, filename in symbol_names.items():
        path = root / filename
        if not path.exists():
            raise FileNotFoundError(path)
        out[key] = pd.read_csv(path, parse_dates=["date"])
    return out
