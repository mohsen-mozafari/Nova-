"""Statistically conservative champion/challenger promotion gates."""
from __future__ import annotations
import numpy as np


def paired_improvement(champion_returns, challenger_returns) -> dict:
    a = np.asarray(champion_returns, dtype=float)
    b = np.asarray(challenger_returns, dtype=float)
    n = min(len(a), len(b))
    if n < 30: return {"eligible": False, "reason":"insufficient_paired_oos", "samples":n}
    d = b[:n] - a[:n]
    mean = float(np.mean(d)); se = float(np.std(d, ddof=1) / np.sqrt(n)) if n > 1 else 0.0
    lower = mean - 1.96 * se; upper = mean + 1.96 * se
    return {"eligible": True, "samples": n, "mean_improvement": mean, "ci95_lower": lower, "ci95_upper": upper, "promote": bool(lower > 0)}


def promotion_gate(champion_returns, challenger_returns, *, min_samples=120, min_lower_bound=0.0) -> dict:
    from statistical_gates import edge_gate
    return edge_gate(challenger_returns, champion_returns, min_samples=min_samples, min_lower=min_lower_bound)
