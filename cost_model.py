"""Asset-aware execution-cost model for research/paper trading.

The base bps table is only a prior. When market-quality inputs are available,
`estimate_round_trip_cost` adapts costs to spread, depth, volatility and liquidity.
"""
from __future__ import annotations
import os, math

DEFAULTS_BPS = {
    "BTCIRT": 35.0, "BTCUSDT": 25.0, "ETHIRT": 40.0, "ETHUSDT": 30.0,
    "USDTIRT": 20.0, "عیار": 30.0, "سیلور": 35.0,
}

def _canonical_cost_key(symbol: str) -> str:
    key = str(symbol).strip()
    try:
        from instrument_registry import resolve
        spec = resolve(key)
        return spec.symbol
    except Exception:
        aliases = {"عیار (طلا)": "عیار", "سیلور (نقره)": "سیلور", "BTC/Nobitex": "BTCIRT", "ETH/Nobitex": "ETHIRT"}
        return aliases.get(key, key)

def round_trip_cost_bps(symbol: str) -> float:
    key = _canonical_cost_key(symbol)
    env = os.environ.get(f"TRADINGBOT_COST_BPS_{key.upper().replace('/', '_').replace(' ', '_')}")
    try:
        return max(0.0, float(env)) if env is not None else DEFAULTS_BPS.get(key, DEFAULTS_BPS["USDTIRT"])
    except ValueError:
        return DEFAULTS_BPS.get(key, DEFAULTS_BPS["USDTIRT"])

def estimate_round_trip_cost(symbol: str, *, notional: float = 0.0, spread_bps: float | None = None,
                             depth_notional: float | None = None, volatility_pct: float | None = None,
                             liquidity_score: float | None = None) -> dict:
    """Return a conservative, auditable all-in round-trip cost estimate in bps.

    `spread_bps` is interpreted as the full bid/ask width. `depth_notional` is
    the executable notional near the top of book. Impact grows sub-linearly
    with participation. Missing inputs fall back to explicit, documented priors.
    """
    base = float(round_trip_cost_bps(symbol))
    spread_component = max(0.0, float(spread_bps)) if spread_bps is not None else base * 0.35
    if depth_notional and notional and float(depth_notional) > 0:
        participation = max(0.0, float(notional) / float(depth_notional))
        impact = min(base * 2.5, max(0.0, base * 0.55 * math.sqrt(participation)))
    else:
        impact = base * 0.25
    vol_adj = 0.0 if volatility_pct is None else min(base, max(0.0, float(volatility_pct)) * 0.05)
    liq_adj = 0.0 if liquidity_score is None else base * max(0.0, min(1.0, 1.0-float(liquidity_score))) * 0.35
    fees = max(0.0, base * 0.40)
    total = max(base, fees + spread_component + impact + vol_adj + liq_adj)
    participation_pct = None if not depth_notional or not notional else round(100*float(notional)/float(depth_notional),4)
    return {"symbol":str(symbol),"base_bps":round(base,4),"fees_bps":round(fees,4),"spread_bps":round(spread_component,4),"impact_bps":round(impact,4),"volatility_adjustment_bps":round(vol_adj,4),"liquidity_adjustment_bps":round(liq_adj,4),"round_trip_bps":round(total,4),"participation_pct":participation_pct, "assumptions":{"spread_is_full_width":True,"impact_model":"sqrt_participation_conservative_prior","missing_inputs_fallback":"explicit_asset_prior"}}

def calibrate_cost_from_fills(observations):
    """Estimate realized all-in round-trip cost without double-counting fees.

    Preferred schemas:
    * ``total_realized_cost_bps``: already all-in; use as-is.
    * ``realized_cost_bps``: legacy field interpreted as all-in; use as-is.
    * otherwise ``slippage_bps`` + ``fee_bps`` are combined.
    """
    vals=[]
    for x in observations or []:
        try:
            if x.get("total_realized_cost_bps") is not None:
                total = float(x["total_realized_cost_bps"])
            elif x.get("realized_cost_bps") is not None:
                total = float(x["realized_cost_bps"])
            else:
                total = float(x.get("slippage_bps", 0)) + float(x.get("fee_bps", 0))
            vals.append(max(0.0, total))
        except Exception:
            pass
    if len(vals)<10: return {"status":"insufficient_data","samples":len(vals)}
    import numpy as np
    a=np.asarray(vals,float)
    return {"status":"ok","samples":len(a),"median_bps":float(np.median(a)),"p90_bps":float(np.quantile(a,.9)),"p99_bps":float(np.quantile(a,.99)),"mean_bps":float(a.mean())}

def stress_costs(symbol: str, **market_kwargs) -> dict:
    est = estimate_round_trip_cost(symbol, **market_kwargs)
    base = est["round_trip_bps"]
    return {"base_bps": base, "stress_bps": base * 1.75, "severe_stress_bps": base * 2.75, "components": est}


def apply_base_cost_to_risk_config(risk_config, symbol: str):
    """Return a copy of RiskConfig whose fee+slippage round-trip matches the central base cost.

    This does not pretend to reproduce dynamic spread/impact; those remain in
    ``estimate_round_trip_cost``. It prevents the common backtest default from
    silently disagreeing with symbol-specific economics.
    """
    from dataclasses import replace
    base_bps = float(round_trip_cost_bps(symbol))
    per_side_pct = base_bps / 200.0
    fee_pct = per_side_pct * 0.60
    slippage_pct = per_side_pct * 0.40
    return replace(risk_config, fee_pct=fee_pct, slippage_pct=slippage_pct)
