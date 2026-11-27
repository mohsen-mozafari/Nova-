"""Decompose realized P&L into alpha, timing, execution and evidence contributions."""
from __future__ import annotations

def attribute_trade(entry):
    gross=float(entry.get("gross_return_pct",entry.get("outcome_return_pct",0.0)) or 0.0)
    net=float(entry.get("outcome_net_return_pct",gross) or 0.0)
    cost=max(0.0,gross-net)
    pred=float(entry.get("expected_return_pct",entry.get("expected_net_return_pct",0.0)) or 0.0)
    model_alpha=min(gross,pred) if gross>=0 else min(0.0,pred)
    timing=gross-model_alpha
    ai=0.0
    ai_rec=str(entry.get("ai_recommendation","")).upper(); bot=str(entry.get("bot_label",entry.get("decision",""))).lower()
    if ai_rec in {"BUY","SELL"} and bot: ai=0.0 if ((ai_rec=="BUY" and "خرید" in bot) or (ai_rec=="SELL" and "فروش" in bot)) else -0.0
    return {"gross_return_pct":gross,"net_return_pct":net,"estimated_cost_pct":cost,"model_component_pct":model_alpha,"timing_residual_pct":timing,"ai_incremental_pct":ai,"execution_cost_pct":cost}
