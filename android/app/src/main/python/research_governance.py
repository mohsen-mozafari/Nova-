"""Production research gates: evidence quality before any signal promotion."""
from __future__ import annotations
from dataclasses import dataclass

@dataclass
class EvidenceGate:
    passed: bool
    reasons: list[str]
    metrics: dict


def gate(*, oos_samples: int, min_oos: int = 120, calibrated: bool, ece: float | None,
         brier: float | None, baseline_skill: float | None, paired_ci_lower: float | None,
         net_return_lower: float | None, max_drawdown: float | None = None,
         calibration_samples: int | None = None, mce: float | None = None,
         calibration_slope: float | None = None, calibration_intercept: float | None = None) -> EvidenceGate:
    reasons=[]
    if oos_samples < min_oos: reasons.append("insufficient_oos")
    if not calibrated: reasons.append("uncalibrated")
    if ece is not None and ece > 0.06: reasons.append("ece_too_high")
    if mce is not None and mce > 0.15: reasons.append("mce_too_high")
    if calibration_samples is not None and calibration_samples < 40: reasons.append("insufficient_calibration_samples")
    if calibration_slope is not None and not (0.75 <= calibration_slope <= 1.33): reasons.append("calibration_slope_unstable")
    if calibration_intercept is not None and abs(calibration_intercept) > 0.20: reasons.append("calibration_intercept_shift")
    if brier is not None and brier > 0.25: reasons.append("brier_too_high")
    if baseline_skill is not None and baseline_skill <= 0: reasons.append("no_baseline_skill")
    if paired_ci_lower is not None and paired_ci_lower <= 0: reasons.append("no_statistically_supported_improvement")
    if net_return_lower is not None and net_return_lower <= 0: reasons.append("negative_economic_oos_lower_bound")
    metrics={"oos_samples":oos_samples,"ece":ece,"brier":brier,"baseline_skill":baseline_skill,"paired_ci_lower":paired_ci_lower,"net_return_lower":net_return_lower,"max_drawdown":max_drawdown,"calibration_samples":calibration_samples,"mce":mce,"calibration_slope":calibration_slope,"calibration_intercept":calibration_intercept}
    return EvidenceGate(not reasons,reasons,metrics)


def holdout_integrity(*, locked: bool, dataset_hash: str | None, expected_hash: str | None = None) -> EvidenceGate:
    """Separate locked-final-holdout integrity from model score metrics."""
    reasons = []
    if not locked:
        reasons.append("final_holdout_not_locked")
    if not dataset_hash:
        reasons.append("missing_holdout_hash")
    if expected_hash is not None and str(dataset_hash) != str(expected_hash):
        reasons.append("holdout_hash_mismatch")
    return EvidenceGate(not reasons, reasons, {"locked": bool(locked), "dataset_hash": dataset_hash, "expected_hash": expected_hash})


def statistical_promotion_check(returns, baseline_returns, *, min_samples=120, min_lower_bound=0.0) -> EvidenceGate:
    """Conservative promotion helper based on bootstrap CI of paired OOS excess return."""
    from statistical_gates import edge_gate
    r=edge_gate(returns, baseline_returns, min_samples=min_samples, min_lower=min_lower_bound)
    if not r.get("eligible"):
        return EvidenceGate(False,[str(r.get("reason","statistical_gate_failed"))],r)
    ci=r.get("ci95") or {}
    ok=float(ci.get("lower",-1.0)) > float(min_lower_bound)
    return EvidenceGate(ok, [] if ok else ["bootstrap_lower_bound_not_positive"], {"samples":r.get("samples"),"bootstrap_ci":ci})
