"""Context-aware, walk-forward evolutionary learner for factor weights.

Design goals:
- never let future outcomes train an earlier decision;
- learn per symbol/horizon/regime when enough evidence exists;
- keep a champion and only replace it when the challenger wins a fresh holdout;
- mutate around the incumbent instead of allowing abrupt coefficient jumps;
- use recency weighting so five years of history do not permanently dominate a
  changing market regime;
- expose generation/validation diagnostics for auditability.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Any

import numpy as np
import os

if os.environ.get("NOVA_USE_NUMPY_ML", "0").strip().lower() in {"1", "true", "yes"}:
    from android_ml_compat import LogisticRegression
else:
    try:
        from sklearn.linear_model import LogisticRegression
    except ImportError:
        from android_ml_compat import LogisticRegression

from cost_model import round_trip_cost_bps


@dataclass
class Candidate:
    name: str
    weights: dict[str, float]
    score: float = -1e9
    accuracy: float = 0.5
    mean_net_return: float = 0.0


def context_key(entry: dict) -> str:
    symbol = str(entry.get("symbol") or "GLOBAL").upper()
    try:
        horizon = int(entry.get("horizon_days") or 0)
    except Exception:
        horizon = 0
    regime = str(entry.get("regime") or ((entry.get("report_metadata") or {}).get("regime") or {}).get("label") or "unknown").lower()
    return f"{symbol}|h{horizon}|{regime}"


def _safe_date(entry: dict) -> datetime:
    raw = str(entry.get("date") or entry.get("resolve_after") or "")
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except Exception:
        return datetime.min.replace(tzinfo=timezone.utc)


def _ordered(entries: list[dict]) -> list[dict]:
    return sorted(entries, key=_safe_date)


def _feature_matrix(entries: list[dict], names: list[str]):
    """Build features + *market* outcome labels without conditioning on the prior action.

    ``outcome_return_pct`` is the direction-neutral future market return from the
    analysis price to the resolution price.  ``outcome_net_return_pct`` is a
    counterfactual/policy-conditioned result and MUST NOT be used as the learner
    target because doing so teaches the model to reproduce the previous policy.
    """
    X = np.array([[float((e.get("factors") or {}).get(n, {}).get("score", 0.0)) for n in names] for e in entries], dtype=float)
    values = []
    for e in entries:
        raw = e.get("future_market_return_pct")
        if raw is None:
            raw = e.get("outcome_return_pct")
        # Legacy test/old-journal compatibility only when no directional decision
        # exists. A real policy-conditioned outcome must never become the target.
        if raw is None and not (e.get("decision") or e.get("recommendation")):
            raw = e.get("outcome_net_return_pct")
        if raw is None:
            raise ValueError("learner row lacks a direction-neutral market outcome")
        values.append(float(raw))
    market_return = np.asarray(values, dtype=float)
    y = (market_return > 0.0).astype(int)
    return X, y, market_return


def _recency_weights(entries: list[dict], half_life: int = 180) -> np.ndarray:
    dates = [_safe_date(e) for e in entries]
    newest = max(dates) if dates else datetime.now(timezone.utc)
    age_days = np.array([max(0.0, (newest - d).total_seconds() / 86400.0) for d in dates])
    return np.power(0.5, age_days / max(1.0, float(half_life)))


def _logistic_weights(X, y, sample_weight=None) -> np.ndarray:
    if len(set(y.tolist())) < 2:
        return np.zeros(X.shape[1], dtype=float)
    model = LogisticRegression(max_iter=2000, C=0.6, class_weight="balanced")
    model.fit(X, y, sample_weight=sample_weight)
    return model.coef_[0].astype(float)


def _predict(weights, X):
    score = X @ weights
    return (score >= 0).astype(int)


def _evaluate(weights: np.ndarray, X, y, market_returns, *, round_trip_cost_pct: float = 0.0) -> tuple[float, float, float]:
    """Evaluate direction against the direction-neutral future market return.

    The prediction chooses long vs short; the outcome is the market return itself.
    Cost is charged once as an all-in round-trip percentage.
    """
    if len(X) == 0:
        return -1e9, 0.5, 0.0
    pred = _predict(weights, X)
    accuracy = float(np.mean(pred == y))
    cost = max(0.0, float(round_trip_cost_pct))
    directional = np.where(pred == 1, market_returns - cost, -market_returns - cost)
    mean_net = float(np.mean(directional))
    score = 0.55 * accuracy + 0.45 * (0.5 + np.tanh(mean_net / 2.0) / 2.0)
    return float(score), accuracy, mean_net


def _normalise(raw: np.ndarray, names: list[str]) -> dict[str, dict[str, float]]:
    raw = np.asarray(raw, dtype=float)
    if not np.any(np.isfinite(raw)) or np.max(np.abs(raw)) < 1e-9:
        raw = np.ones(len(names), dtype=float)
    mags = np.abs(raw)
    total = float(mags.sum()) or 1.0
    out = {}
    for n, w in zip(names, raw):
        out[n] = {
            "weight": round(float(abs(w) / total * len(names)), 4),
            "direction": 1 if w >= 0 else -1,
        }
    return out


def _decode_weights(meta: dict | None, names: list[str]) -> np.ndarray:
    if not meta:
        return np.ones(len(names), dtype=float)
    src = meta.get("weights") if "weights" in meta and isinstance(meta.get("weights"), dict) else meta
    out = []
    for n in names:
        item = src.get(n, {}) if isinstance(src, dict) else {}
        if isinstance(item, dict):
            out.append(float(item.get("weight", 1.0)) * (1 if int(item.get("direction", 1)) >= 0 else -1))
        else:
            out.append(float(item) if item is not None else 1.0)
    return np.array(out, dtype=float)


def _mutate(base: np.ndarray, rng: np.random.Generator, sigma: float = 0.15, flips: bool = False) -> np.ndarray:
    out = base * (1.0 + rng.normal(0.0, sigma, size=base.shape))
    out = np.clip(out, -3.0, 3.0)
    if flips and len(out):
        mask = rng.random(len(out)) < 0.08
        out[mask] *= -1.0
    return out


def evolve_context(entries: list[dict], incumbent: dict | None = None, *, min_samples: int = 120,
                   validation_frac: float = 0.15, promotion_frac: float = 0.15, final_frac: float = 0.20,
                   purge_days: int | None = None, embargo_days: int | None = None,
                   generations: int = 18, seed: int = 20260818) -> dict:
    """Nested chronological evolution with a locked final holdout.

    Data roles are strictly separated:
      train -> fit logistic/base
      validation -> evolutionary search/tuning ONLY
      promotion -> challenger-vs-incumbent gate ONLY
      final holdout -> report-only, never promotion

    This avoids the previous failure where the final holdout determined promotion.
    """
    entries = _ordered(entries)
    if len(entries) < min_samples:
        return {"status": "insufficient_data", "samples": len(entries), "need": min_samples}

    names = sorted({n for e in entries for n in (e.get("factors") or {}).keys()})
    if not names:
        return {"status": "insufficient_features", "samples": len(entries)}

    X, y, market_returns = _feature_matrix(entries, names)
    n = len(entries)
    final_n = max(10, int(round(n * final_frac)))
    promo_n = max(10, int(round(n * promotion_frac)))
    val_n = max(15, int(round(n * validation_frac)))
    train_end = max(10, n - val_n - promo_n - final_n)
    val_end = min(n - promo_n - final_n, train_end + val_n)
    promo_end = min(n - final_n, val_end + promo_n)

    if train_end < 30 or len(range(train_end, val_end)) < 10 or len(range(val_end, promo_end)) < 10 or len(range(promo_end, n)) < 10:
        return {"status": "insufficient_validation", "samples": n,
                "train_samples": train_end, "validation_samples": max(0, val_end-train_end),
                "promotion_samples": max(0, promo_end-val_end), "final_holdout_samples": max(0, n-promo_end)}

    # Purge is tied to the prediction horizon, not a fixed seven-day constant.
    # This prevents overlapping labels from leaking between train and validation
    # for 30-day/long-horizon decisions. An explicit purge_days may still be
    # supplied for legacy research jobs, but it can never be shorter than horizon.
    try:
        horizon_days = max(1, int(entries[0].get("horizon_days") or 1))
    except Exception:
        horizon_days = 1
    configured_purge = int(purge_days) if purge_days is not None else horizon_days
    effective_purge_days = max(horizon_days, configured_purge)
    try:
        from runtime_config import LEARNING_PURGE_MULTIPLIER
        effective_purge_days = max(horizon_days, int(round(effective_purge_days * LEARNING_PURGE_MULTIPLIER)))
    except Exception:
        pass
    purge_n = 0
    boundary = _safe_date(entries[train_end])
    previous = _safe_date(entries[train_end - 1]) if train_end > 0 else datetime.min.replace(tzinfo=timezone.utc)
    if boundary != datetime.min.replace(tzinfo=timezone.utc) and previous < boundary:
        cutoff = boundary.timestamp() - effective_purge_days * 86400
        purge_n = sum(1 for e in entries[:train_end] if _safe_date(e).timestamp() >= cutoff)
    fit_end = max(10, train_end - purge_n)

    # Embargo is a temporal quarantine after each model-selection boundary.
    # It is expressed in calendar days and translated to actual row counts from
    # the observed timestamps, so irregular market calendars do not over/under-embargo.
    if embargo_days is None:
        embargo_days = effective_purge_days
    embargo_days = max(0, int(embargo_days))
    # Do not consume a validation/promotion/holdout slice merely to satisfy an
    # embargo on a tiny research sample. Enable the temporal quarantine only
    # when timestamps are strictly increasing and enough observations remain.
    ordered_dates = [_safe_date(e) for e in entries]
    strictly_ordered = all(a < b for a, b in zip(ordered_dates, ordered_dates[1:]))
    minimum_required = 10 + 10 + 10 + 10
    if not strictly_ordered or n < minimum_required + 3 * max(0, embargo_days):
        embargo_days = 0

    def _embargo_end(start_idx: int):
        if embargo_days <= 0 or start_idx >= n:
            return start_idx
        start = _safe_date(entries[start_idx])
        if start == datetime.min.replace(tzinfo=timezone.utc):
            return start_idx
        cutoff_ts = start.timestamp() + embargo_days * 86400
        idx = start_idx
        while idx < n and _safe_date(entries[idx]).timestamp() < cutoff_ts:
            idx += 1
        return idx

    val_start = _embargo_end(train_end)
    promo_start = _embargo_end(val_end)
    final_start = _embargo_end(promo_end)
    Xtr, ytr, rtr = X[:fit_end], y[:fit_end], market_returns[:fit_end]
    Xva, yva, rva = X[val_start:val_end], y[val_start:val_end], market_returns[val_start:val_end]
    Xpr, ypr, rpr = X[promo_start:promo_end], y[promo_start:promo_end], market_returns[promo_start:promo_end]
    Xte, yte, rte = X[final_start:], y[final_start:], market_returns[final_start:]
    if min(map(len, (Xva, Xpr, Xte))) < 10:
        return {"status": "insufficient_validation", "samples": n, "effective_purge_days": effective_purge_days,
                "embargo_days": embargo_days, "validation_samples": len(Xva),
                "promotion_samples": len(Xpr), "final_holdout_samples": len(Xte)}
    if len(set(ytr.tolist())) < 2 or len(set(yva.tolist())) < 2:
        return {"status": "insufficient_class_balance", "samples": n}

    symbol = str(entries[0].get("symbol") or "").upper()
    cost_bps = float(round_trip_cost_bps(symbol)) if symbol else 35.0
    cost_pct = cost_bps / 100.0

    base = _decode_weights(incumbent, names)
    try:
        logistic = _logistic_weights(Xtr, ytr, sample_weight=_recency_weights(entries[:fit_end]))
    except Exception:
        logistic = base.copy()

    rng = np.random.default_rng(seed + n)
    population = [base.copy(), logistic.copy()]
    for gen in range(max(1, generations)):
        new_pop = list(population)
        for parent in population:
            new_pop.append(_mutate(parent, rng, sigma=0.12 if gen < generations // 2 else 0.06, flips=(gen % 6 == 0)))
        scored = []
        for w in new_pop:
            score, acc, mean_net = _evaluate(w, Xva, yva, rva, round_trip_cost_pct=cost_pct)
            scored.append((score, w, acc, mean_net))
        scored.sort(key=lambda x: x[0], reverse=True)
        population = [x[1] for x in scored[:4]]

    best = population[0]
    train_score, train_acc, train_net = _evaluate(best, Xtr, ytr, rtr, round_trip_cost_pct=cost_pct)
    val_score, val_acc, val_net = _evaluate(best, Xva, yva, rva, round_trip_cost_pct=cost_pct)
    promo_score, promo_acc, promo_net = _evaluate(best, Xpr, ypr, rpr, round_trip_cost_pct=cost_pct)
    final_score, final_acc, final_net = _evaluate(best, Xte, yte, rte, round_trip_cost_pct=cost_pct)
    # A first champion must beat the same static equal-weight baseline used
    # to initialize the search. Absence of an incumbent is not evidence that a
    # challenger is good enough to promote.
    inc_promo = _evaluate(base, Xpr, ypr, rpr, round_trip_cost_pct=cost_pct)
    challenger_wins = promo_score > inc_promo[0] + 0.015

    old = base.copy()
    denom = np.maximum(np.abs(old), 0.25)
    relative_change = float(np.mean(np.abs(best - old) / denom))
    promotion_reasons = []
    if not challenger_wins:
        promotion_reasons.append("challenger_did_not_beat_promotion_baseline")
    # With no Champion, an unchanged equal-weight vector is not a learned model.
    # This explicit check also prevents an accidentally optimistic evaluator from
    # promoting the initial baseline simply because it has positive returns.
    if not incumbent and relative_change <= 1e-9:
        challenger_wins = False
        promotion_reasons.append("no_learned_weight_change_from_static_baseline")
    if incumbent and relative_change > 0.75:
        challenger_wins = False
        promotion_reasons.append("weight_change_exceeds_incumbent_safety_limit")

    # Promotion requires positive net return after the central round-trip cost,
    # in addition to beating the incumbent/baseline on the isolated promotion
    # slice. A small negative return is not an acceptable first champion.
    promoted = bool(challenger_wins and promo_acc >= 0.50 and promo_net > 0.0)
    chosen = best if promoted else old
    generation = int((incumbent or {}).get("generation", 0) or 0) + (1 if promoted else 0)
    payload = {
        "generation": generation,
        "weights": _normalise(chosen, names),
        "context": context_key(entries[0]),
        "feature_names": names,
        "trained_on_samples": n,
        "train_samples": len(Xtr),
        "validation_samples": len(Xva),
        "promotion_samples": len(Xpr),
        "final_holdout_samples": len(Xte),
        "purged_samples": purge_n,
        "horizon_days": horizon_days,
        "effective_purge_days": effective_purge_days,
        "effective_embargo_days": embargo_days,
        "embargoed_validation_rows": max(0, val_start - train_end),
        "embargoed_promotion_rows": max(0, promo_start - val_end),
        "embargoed_final_rows": max(0, final_start - promo_end),
        "round_trip_cost_bps": round(cost_bps, 4),
        "train_accuracy": round(train_acc, 4),
        "train_mean_net_return": round(train_net, 5),
        "validation_accuracy": round(val_acc, 4),
        "validation_mean_net_return": round(val_net, 5),
        "promotion_accuracy": round(promo_acc, 4),
        "promotion_mean_net_return": round(promo_net, 5),
        "final_holdout_accuracy": round(final_acc, 4),
        "final_holdout_mean_net_return": round(final_net, 5),
        "incumbent_promotion_accuracy": round(inc_promo[1], 4),
        "incumbent_promotion_mean_net_return": round(inc_promo[2], 5),
        "promotion_comparator": "incumbent_champion" if incumbent else "static_equal_weight_baseline",
        "relative_weight_change": round(relative_change, 4),
        "promotion_reasons": promotion_reasons,
        "promoted": promoted,
        "method": "nested_walk_forward_evolutionary_logistic",
        "final_holdout_locked": True,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    payload["artifact_hash"] = hashlib.sha256(canonical).hexdigest()
    payload["status"] = "updated" if promoted else "rejected_challenger"
    return payload


def five_year_synthetic_audit(*, seed: int = 20260818, years: int = 5) -> dict:
    """Deterministic 5-year regime-shift smoke experiment for CI/audit purposes."""
    rng = np.random.default_rng(seed)
    n = years * 252
    entries = []
    regimes = ("bull", "bear", "sideways")
    coefs = {
        "bull": np.array([1.0, -0.2, 0.1, 0.0, 0.0, 0.0]),
        "bear": np.array([0.0, 0.9, -0.5, 0.0, 0.0, 0.0]),
        "sideways": np.array([0.0, 0.0, 0.25, 0.85, -0.35, 0.15]),
    }
    for i in range(n):
        regime = regimes[(i // 210) % len(regimes)]
        x = rng.normal(size=6)
        latent = float(coefs[regime] @ x + rng.normal(scale=0.85))
        ret = float(latent * 0.45 + rng.normal(scale=0.55))
        entries.append({
            "id": str(i), "date": datetime(2020, 1, 1, tzinfo=timezone.utc).timestamp() + i * 86400,
            "symbol": "SYN", "horizon_days": 1, "regime": regime,
            "factors": {f"f{j}": {"score": float(x[j])} for j in range(6)},
            "outcome_return_pct": ret, "future_market_return_pct": ret,
        })
    for e in entries:
        e["date"] = datetime.fromtimestamp(e["date"], tz=timezone.utc).isoformat()
    baseline = np.ones(6)
    X, y, ret = _feature_matrix(entries, [f"f{i}" for i in range(6)])
    base_score, base_acc, base_net = _evaluate(baseline, X[-252:], y[-252:], ret[-252:], round_trip_cost_pct=round_trip_cost_bps("SYN")/100.0)
    context_entries = [e for e in entries if e["regime"] == "sideways"]
    split = max(60, int(len(context_entries) * 0.65))
    train_context, final_context = context_entries[:split], context_entries[split:]
    learned = evolve_context(train_context, None, min_samples=120, seed=seed)
    if learned.get("status") in {"updated", "rejected_challenger"} and len(final_context) >= 30:
        w = _decode_weights(learned, [f"f{i}" for i in range(6)])
        lx, ly, lr = _feature_matrix(final_context, [f"f{i}" for i in range(6)])
        learned_score, learned_acc, learned_net = _evaluate(w, lx, ly, lr)
    else:
        learned_score = learned_acc = learned_net = None
    return {
        "years": years, "samples": n,
        "baseline_last_year_accuracy": round(base_acc, 4),
        "baseline_last_year_mean_net_return": round(base_net, 5),
        "learned_context_accuracy": None if learned_acc is None else round(learned_acc, 4),
        "learned_context_mean_net_return": None if learned_net is None else round(learned_net, 5),
        "learning_result": learned,
        "learned_evaluation_set": "untouched_final_context_slice",
        "passes": bool(learned_acc is not None and learned_net >= base_net - 0.10),
    }
