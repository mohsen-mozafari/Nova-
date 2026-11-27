"""Conservative execution simulator for research/paper trading.

This is not an exchange matcher. It approximates spread, explicit slippage,
participation-based market impact, latency risk and partial-fill probability.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
import math

@dataclass
class ExecutionEstimate:
    side: str
    reference_price: float
    expected_fill_price: float
    spread_cost_pct: float
    slippage_pct: float
    impact_pct: float
    total_cost_pct: float
    latency_ms: int
    assumptions: dict
    fee_cost_pct: float = 0.0
    queue_position_ratio: float = 0.0
    adverse_selection_bps: float = 0.0
    def as_dict(self): return asdict(self)

def estimate_fill(side: str, price: float, *, bid: float | None = None, ask: float | None = None,
                  slippage_bps: float = 5.0, fee_bps: float = 0.0, latency_ms: int = 250, notional: float = 0.0,
                  depth_notional: float | None = None, volatility_pct: float = 0.0,
                  fill_horizon_seconds: float = 30.0) -> ExecutionEstimate:
    side=str(side).upper(); p=float(price)
    if side not in {"BUY","SELL"} or p <= 0: raise ValueError("side must be BUY/SELL and price must be positive")
    spread_half_pct=0.0; reference=p
    if bid is not None and ask is not None and float(ask) >= float(bid) > 0:
        mid=(float(ask)+float(bid))/2.0
        reference=mid
        spread_half_pct=(float(ask)-float(bid))/mid*50.0
        p=float(ask) if side=="BUY" else float(bid)
    slip=max(0.0,float(slippage_bps))/100.0
    ratio=0.0 if not depth_notional or depth_notional <= 0 else max(0.0,float(notional)/float(depth_notional))
    impact=min(3.0, 0.12*math.sqrt(ratio) + 0.02*max(0.0,float(volatility_pct)))
    latency_risk=min(1.5, max(0.0,float(latency_ms))/10000.0 * max(1.0,float(volatility_pct)))
    fee_pct=max(0.0,float(fee_bps))/100.0
    total=spread_half_pct + slip + impact + latency_risk + fee_pct
    direction=1.0 if side=="BUY" else -1.0
    fill=p*(1.0+direction*(slip+impact+latency_risk)/100.0)
    participation=min(1.0, ratio) if ratio else 0.0
    # Very deep books tend toward full fills; high participation lowers probability.
    queue_position=max(0.0,min(1.0,participation*0.75))
    adverse_selection=min(20.0,max(0.0,0.5*float(volatility_pct)+0.15*latency_ms/10.0))
    fill_probability=max(0.05,min(0.995,0.98 - 0.65*participation - 0.002*max(0,float(volatility_pct)) - 0.2*queue_position))
    partial_fill_ratio=max(0.05,min(1.0,1.0-0.55*participation))
    return ExecutionEstimate(side, float(price), float(fill), round(spread_half_pct,6), round(slip,6), round(impact,6), round(total,6), int(latency_ms), {
        "slippage_bps":slippage_bps,"fee_bps":fee_bps,"fee_cost_pct":round(fee_pct,6),"latency_ms":latency_ms,"notional":notional,"depth_notional":depth_notional,
        "volatility_pct":volatility_pct,"fill_horizon_seconds":fill_horizon_seconds,"participation_ratio":round(ratio,6),
        "estimated_fill_probability":round(fill_probability,6),"estimated_partial_fill_ratio":round(partial_fill_ratio,6),"queue_position_ratio":round(queue_position,6),"adverse_selection_bps":round(adverse_selection,4),
    }, fee_cost_pct=round(fee_pct,6))


def _walk_book(side: str, levels, notional: float):
    """Walk actual order-book levels and return VWAP/filled-notional."""
    remaining = max(0.0, float(notional))
    spent = 0.0
    filled = 0.0
    for level in levels or []:
        if not isinstance(level, (list, tuple)) or len(level) < 2:
            continue
        price = float(level[0]); qty = float(level[1])
        if price <= 0 or qty <= 0:
            continue
        capacity = price * qty
        take = min(remaining, capacity)
        spent += take
        filled += take / price
        remaining -= take
        if remaining <= 1e-12:
            break
    return (spent / filled if filled > 0 else None), filled, max(0.0, remaining)


def estimate_fill_from_orderbook(side: str, *, notional: float, bids=None, asks=None,
                                  fee_bps: float = 0.0, latency_ms: int = 250, volatility_pct: float = 0.0,
                                  fill_horizon_seconds: float = 30.0) -> ExecutionEstimate:
    """Research-grade fill estimate using actual order-book levels when available.

    Unlike the scalar slippage fallback, this method walks the book and reports
    partial-fill ratio. It still remains a simulator, not a queue-position matcher.
    """
    side = str(side).upper()
    levels = asks if side == "BUY" else bids if side == "SELL" else None
    if side not in {"BUY", "SELL"}:
        raise ValueError("side must be BUY/SELL")
    levels = levels or []
    if not levels:
        raise ValueError("orderbook levels are required")
    best = float(levels[0][0])
    vwap, filled_qty, remaining_notional = _walk_book(side, levels, notional)
    if vwap is None:
        raise ValueError("orderbook has no executable liquidity")
    reference = best
    slippage_pct = abs(vwap / reference - 1.0) * 100.0
    fill_ratio = 0.0 if notional <= 0 else max(0.0, min(1.0, 1.0 - remaining_notional / float(notional)))
    adverse_selection_bps = min(50.0, max(0.0, 0.5 * float(volatility_pct) + 0.15 * float(latency_ms) / 10.0))
    latency_pct = min(1.5, (max(0.0, float(latency_ms)) / 10000.0) * max(1.0, float(volatility_pct)))
    impact_pct = max(0.0, slippage_pct - 0.5 * (abs(float(levels[0][0]) / vwap - 1.0) * 100.0))
    fee_pct = max(0.0, float(fee_bps)) / 100.0
    total_cost_pct = slippage_pct + latency_pct + fee_pct
    direction = 1.0 if side == "BUY" else -1.0
    expected = vwap * (1.0 + direction * latency_pct / 100.0)
    assumptions = {
        "method": "orderbook_walk",
        "notional": float(notional),
        "fee_bps": float(fee_bps),
        "fee_cost_pct": float(fee_pct),
        "filled_notional": float(notional * fill_ratio),
        "remaining_notional": float(remaining_notional),
        "fill_ratio": float(fill_ratio),
        "latency_ms": int(latency_ms),
        "volatility_pct": float(volatility_pct),
        "fill_horizon_seconds": float(fill_horizon_seconds),
        "best_price": best,
        "levels_used": int(len(levels)),
    }
    return ExecutionEstimate(
        side=side, reference_price=reference, expected_fill_price=expected,
        spread_cost_pct=0.0, slippage_pct=round(slippage_pct, 6),
        impact_pct=round(impact_pct, 6), total_cost_pct=round(total_cost_pct, 6),
        fee_cost_pct=round(fee_pct, 6), latency_ms=int(latency_ms), assumptions=assumptions,
        queue_position_ratio=max(0.0, 1.0 - fill_ratio),
        adverse_selection_bps=round(adverse_selection_bps, 4),
    )
