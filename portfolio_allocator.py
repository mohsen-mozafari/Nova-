"""Conservative signal-to-portfolio allocator.

Weights are based on positive expected net return, uncertainty-aware volatility,
liquidity and explicit caps. SELL is treated as EXIT for spot portfolios unless
``allow_short`` is explicitly enabled by the caller.
"""
from __future__ import annotations
import math


def allocate(signals: list[dict], *, capital: float = 1.0, max_weight: float = 0.35,
             min_weight: float = 0.0, allow_short: bool = False) -> dict:
    capital = float(capital)
    if capital <= 0 or max_weight <= 0:
        raise ValueError("capital and max_weight must be positive")
    candidates = []
    for s in signals or []:
        symbol = str(s.get("symbol", "")).strip()
        action = str(s.get("recommendation", s.get("action", "HOLD"))).upper()
        try:
            ev = float(s.get("expected_net_return_pct", s.get("expected_return_pct", 0.0)))
            vol = max(0.0, float(s.get("volatility_pct", 0.0)))
            liq = max(0.0, min(1.0, float(s.get("liquidity_score", 1.0))))
            prob = max(0.0, min(1.0, float(s.get("probability", s.get("probability_up", 0.5)))))
        except (TypeError, ValueError):
            continue
        if not symbol or action == "HOLD":
            continue
        if action == "SELL" and not allow_short:
            continue
        directional_ev = ev if action == "BUY" else abs(ev)
        if directional_ev <= 0:
            continue
        risk = max(vol, 0.25)
        confidence = max(0.0, min(1.0, abs(prob - 0.5) * 2.0))
        score = directional_ev * (0.25 + 0.75 * confidence) * (0.25 + 0.75 * liq) / risk
        candidates.append((symbol, action, score))
    total = sum(x[2] for x in candidates)
    weights = {}
    if total > 0:
        for symbol, action, score in candidates:
            sign = -1.0 if action == "SELL" and allow_short else 1.0
            weights[symbol] = {"action": action, "weight": sign * min(max_weight, max(min_weight, score / total)), "score": score}
    gross = sum(abs(v["weight"]) for v in weights.values())
    if gross > 1.0:
        factor = 1.0 / gross
        for v in weights.values():
            v["weight"] *= factor
    return {"capital": capital, "weights": weights, "gross_exposure": round(sum(abs(v["weight"]) for v in weights.values()), 8),
            "net_exposure": round(sum(v["weight"] for v in weights.values()), 8), "status": "ok" if weights else "no_eligible_signals"}
