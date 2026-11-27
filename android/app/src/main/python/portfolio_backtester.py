"""Non-overlapping, event-driven long-only research backtester.

This module is intentionally small and deterministic. It consumes model
probabilities produced from the locked training block plus the actual close
series on the final test block. A position may only be opened while flat; an
exit is only meaningful while long. This prevents overlapping horizon returns
from being counted as independent trades.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
import numpy as np
import pandas as pd

@dataclass
class PortfolioTrade:
    entry_index: int
    exit_index: int
    entry_price: float
    exit_price: float
    gross_return: float
    net_return: float
    reason: str

    def as_dict(self):
        return asdict(self)

def backtest_long_only(final_df: pd.DataFrame, p_long, p_exit, *, round_trip_cost: float,
                       entry_threshold: float = 0.5, exit_threshold: float = 0.5,
                       max_holding_bars: int = 1) -> dict:
    if final_df is None or final_df.empty or "close" not in final_df.columns:
        return {"status": "insufficient_data", "samples": 0, "trades": 0}
    close = pd.to_numeric(final_df["close"], errors="coerce").to_numpy(dtype=float)
    pl = np.asarray(p_long, dtype=float)
    pe = np.asarray(p_exit, dtype=float) if p_exit is not None else np.full(len(close), np.nan)
    n = min(len(close), len(pl), len(pe))
    close, pl, pe = close[:n], pl[:n], pe[:n]
    valid = np.isfinite(close) & (close > 0)
    trades=[]
    state="FLAT"
    entry_idx=None
    holding=0
    for i in range(n):
        if not valid[i]:
            continue
        if state == "FLAT":
            if np.isfinite(pl[i]) and pl[i] >= entry_threshold:
                entry_idx=i
                state="LONG"
                holding=0
        else:
            holding += 1
            should_exit = np.isfinite(pe[i]) and pe[i] >= exit_threshold
            forced = holding >= max(1, int(max_holding_bars))
            if should_exit or forced:
                reason="MODEL_EXIT" if should_exit else "HORIZON_EXIT"
                entry_price=close[entry_idx]
                exit_price=close[i]
                gross=exit_price/entry_price-1.0
                net=gross-float(round_trip_cost)
                trades.append(PortfolioTrade(entry_idx,i,float(entry_price),float(exit_price),float(gross),float(net),reason))
                state="FLAT"; entry_idx=None; holding=0
    if state == "LONG" and entry_idx is not None:
        i=n-1
        entry_price=close[entry_idx]; exit_price=close[i]
        gross=exit_price/entry_price-1.0
        net=gross-float(round_trip_cost)
        trades.append(PortfolioTrade(entry_idx,i,float(entry_price),float(exit_price),float(gross),float(net),"END_OF_TEST"))
    if not trades:
        return {"status":"ok","samples":int(n),"trades":0,"trade_rate":0.0,"mean_net_return_pct":0.0,
                "trade_mean_net_return_pct":0.0,"max_drawdown_pct":0.0,"profit_factor":None,
                "win_rate_pct":None,"actions":{"LONG":0,"EXIT":0,"FLAT":int(n)}}
    rets=np.array([t.net_return for t in trades],dtype=float)
    equity=np.cumprod(1.0+rets)
    peak=np.maximum.accumulate(equity)
    dd=equity/peak-1.0
    wins=rets[rets>0]; losses=rets[rets<0]
    pf=None if len(losses)==0 else float(wins.sum()/abs(losses.sum()))
    return {
        "status":"ok","samples":int(n),"trades":int(len(trades)),
        "trade_rate":round(float(len(trades)/max(1,n)),6),
        "mean_net_return_pct":round(float(rets.mean()*100),6),
        "trade_mean_net_return_pct":round(float(rets.mean()*100),6),
        "compound_net_return_pct":round(float((equity[-1]-1)*100),6),
        "max_drawdown_pct":round(float(dd.min()*100),6),
        "profit_factor":None if pf is None else round(pf,6),
        "win_rate_pct":round(float((rets>0).mean()*100),6),
        "gross_win_sum_pct":round(float(wins.sum()*100),6),
        "gross_loss_sum_pct":round(float(losses.sum()*100),6),
        "actions":{"LONG":int(len(trades)),"EXIT":int(len(trades)),"FLAT":int(max(0,n-len(trades)))},
        "trades_detail":[t.as_dict() for t in trades],
    }
