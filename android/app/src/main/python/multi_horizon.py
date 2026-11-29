"""Multi-horizon probability orchestration.

Each horizon is a separately trained, OOS-evaluated model. The module never
turns an analyst confidence into a probability; every probability exposed to
the decision layer originates from a calibrated predictive model.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from horizon import HorizonSpec, infer_timeframe_minutes
from runtime_config import (SHORT_HORIZON_DAYS, MEDIUM_HORIZON_DAYS, LONG_HORIZON_DAYS, MIN_MODEL_OOS_SAMPLES,
                             MIN_MODEL_EDGE_VS_BASELINE, MAX_MODEL_BRIER)
from probability_scorer import fit_live_calibrated


@dataclass(frozen=True)
class HorizonModelSpec:
    code: str
    days: int

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "days": self.days}


def default_specs() -> tuple[HorizonModelSpec, ...]:
    return (
        HorizonModelSpec("SHORT", SHORT_HORIZON_DAYS),
        HorizonModelSpec("MEDIUM", MEDIUM_HORIZON_DAYS),
        HorizonModelSpec("LONG", LONG_HORIZON_DAYS),
    )


def fit_all_horizons(df, *, specs=None, extra_features=None, cost_bps=None) -> dict:
    specs = tuple(specs or default_specs())
    timeframe_minutes = infer_timeframe_minutes(df["date"]) or 1440
    result: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for spec in specs:
        try:
            hspec = HorizonSpec.from_days(spec.days, timeframe_minutes)
            meta = fit_live_calibrated(
                df,
                horizon=hspec.candles,
                min_final_test=MIN_MODEL_OOS_SAMPLES,
                extra_features=extra_features,
                cost_bps=cost_bps,
            )
            meta["horizon_spec"] = hspec.as_dict()
            meta["horizon_code"] = spec.code
            result[spec.code] = meta
        except Exception as exc:
            errors[spec.code] = str(exc)
    if not result:
        # Return the per-horizon failure detail as structured data. Raising here
        # used to collapse three independent reasons into one opaque exception,
        # which the Android research panel could not attribute to each horizon.
        for spec in specs:
            errors.setdefault(spec.code, "no_model_generated")
        return {
            "fitted": False,
            "calibrated": False,
            "probability_up": None,
            "horizon_models": {},
            "horizon_errors": errors,
            "horizon_count": 0,
            "horizon_weights": {},
            "horizon_directions": {},
            "training_status": "failed",
            "trained_in_live_path": False,
        }
    canonical = dict(result.get("MEDIUM") or result.get("SHORT") or result.get("LONG") or {})
    # Horizon consensus is weighted by empirical OOS quality, not by model confidence.
    def healthy(m):
        if not (m.get("fitted") and m.get("calibrated") and m.get("probability_up") is not None):
            return False
        # Final-test size is a coverage requirement only; final-test performance
        # must never determine whether a horizon participates in the ensemble.
        if int(m.get("oos_samples", 0) or 0) < MIN_MODEL_OOS_SAMPLES:
            return False
        # Horizon participation uses development-only discrimination and
        # probabilistic skill. Accuracy/edge is retained for reporting but is
        # not used as the eligibility gate because fixed-threshold accuracy can
        # reject a well-ranked, properly-calibrated model.
        sel_auc = m.get("selection_auc")
        if sel_auc is None or float(sel_auc) < 0.53:
            return False
        sel_bss = m.get("selection_brier_skill_score")
        if sel_bss is None or float(sel_bss) <= 0.0:
            return False
        sel_brier = m.get("selection_brier")
        if sel_brier is not None and float(sel_brier) > MAX_MODEL_BRIER:
            return False
        if (m.get("live_drift") or {}).get("status") == "high":
            return False
        return True

    valid = [m for m in result.values() if healthy(m)]
    if valid:
        def quality(m):
            # Final-test metrics are for reporting only. Weighting must use a
            # pre-final development/OOS score when available. Legacy candidates
            # without one receive equal weight rather than reusing the locked test.
            auc=float(m.get("selection_auc", .5)); bss=max(0.0, float(m.get("selection_brier_skill_score", 0.0)))
            raw=max(0.0, (auc-0.5)*2.0) + bss
            return max(0.0, raw)
        raw={m.get("horizon_code"):quality(m) for m in valid}
        if not any(v > 0 for v in raw.values()):
            weights={m.get("horizon_code"):1.0/len(valid) for m in valid}
        else:
            total=sum(raw.values()) or 1.0
            weights={k:v/total for k,v in raw.items()}
        # Do not average probabilities for different events/horizons and expose
        # the result as P(up). That quantity is a directional consensus score,
        # not a calibrated probability of a single event.
        p_up=sum(float(m["probability_up"])*weights.get(m.get("horizon_code"),0) for m in valid)
        directional_consensus_score = 2.0 * p_up - 1.0
        directional_consensus_abs = abs(directional_consensus_score)
        long_p=[(m.get("probability_long_profitable"),weights.get(m.get("horizon_code"),0)) for m in valid if m.get("probability_long_profitable") is not None]
        exit_p=[(m.get("probability_exit_profitable"),weights.get(m.get("horizon_code"),0)) for m in valid if m.get("probability_exit_profitable") is not None]
        # SHORT-open is a separate action and is unavailable in the default spot
        # configuration; do not use EXIT profitability as a fallback for it.
        short_p=[(m.get("probability_short_profitable"),weights.get(m.get("horizon_code"),0)) for m in valid if m.get("probability_short_profitable") is not None]
        def wavg(items):
            return sum(float(v)*w for v,w in items)/sum(w for _,w in items) if items and sum(w for _,w in items)>0 else None
        directions=["UP" if float(m["probability_up"])>.55 else "DOWN" if float(m["probability_up"])<.45 else "FLAT" for m in valid]
        canonical=dict(canonical)
        # Legacy names retained for compatibility only. They are explicitly
        # marked as consensus aggregates and MUST NOT be treated as calibrated
        # probabilities by downstream decision code.
        canonical["cross_horizon_probability_up"]=p_up
        canonical["cross_horizon_probability_down"]=1.0-p_up
        canonical["cross_horizon_directional_consensus_score"] = directional_consensus_score
        canonical["cross_horizon_directional_consensus_abs"] = directional_consensus_abs
        canonical["cross_horizon_probability_semantics"] = "deprecated_weighted_horizon_consensus_not_calibrated_single_event_probability"
        canonical["cross_horizon_long_profitable"]=wavg(long_p)
        canonical["cross_horizon_exit_profitable"]=wavg(exit_p)
        canonical["cross_horizon_short_profitable"]=wavg(short_p)
        canonical["cross_horizon_profitability_semantics"]="diagnostic_weighted_consensus_not_single_horizon_probability"
        canonical["horizon_weights"]=weights
        canonical["horizon_directional_agreement"]=(len(set(directions))==1)
        canonical["horizon_directions"]={m.get("horizon_code"):d for m,d in zip(valid,directions)}
    canonical["horizon_models"] = result
    canonical["horizon_errors"] = errors
    canonical["horizon_count"] = len(result)
    return canonical
