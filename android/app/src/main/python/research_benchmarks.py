"""Baselines, ablations and research-quality gates."""
from __future__ import annotations
import numpy as np, pandas as pd

def benchmark_signals(df):
    c=pd.to_numeric(df["close"],errors="coerce"); r=c.pct_change().fillna(0)
    ma10=c.rolling(10).mean(); ma30=c.rolling(30).mean()
    mom5=r.rolling(5).sum()
    return {"buy_hold":pd.Series(1.0,index=df.index),"momentum_5":np.sign(mom5).fillna(0.0),"ma10_30":np.sign(ma10-ma30).fillna(0.0)}

def strategy_returns(signal,future_returns,cost_rate=0.0):
    s=pd.Series(signal).astype(float).replace([np.inf,-np.inf],0).fillna(0)
    r=pd.Series(future_returns).astype(float).fillna(0)
    trades=(s!=s.shift(1)).astype(float).fillna(0)
    return s*r - trades*float(cost_rate)

def performance(r, *, periods_per_year: float = 252.0):
    r=pd.Series(r,dtype=float).fillna(0); n=len(r)
    if n==0:return {}
    eq=(1+r).cumprod(); peak=eq.cummax(); dd=eq/peak-1
    mean=r.mean(); vol=r.std(ddof=1)
    annualizer = float(periods_per_year) ** 0.5
    sharpe=(mean/vol*annualizer) if vol>0 else 0.0
    downside=r[r<0].std(ddof=1); sortino=(mean/downside*annualizer) if downside and downside>0 else 0.0
    return {"samples":n,"total_return_pct":(eq.iloc[-1]-1)*100,"annualized_sharpe":sharpe,"annualized_sortino":sortino,"max_drawdown_pct":dd.min()*100,"volatility_pct":vol*annualizer*100,"periods_per_year":float(periods_per_year)}

def ablation_report(named_returns): return {str(k):performance(v) for k,v in named_returns.items()}

def require_economic_edge(meta, *, min_trades=30, min_lower_bound=0.0):
    ex=meta.get("oos_execution") or {}; trades=int(ex.get("trades",0) or 0); lb=ex.get("bootstrap_mean_lower_pct")
    return bool(trades>=min_trades and lb is not None and float(lb)>min_lower_bound)
