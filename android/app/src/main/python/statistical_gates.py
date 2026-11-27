"""Research-grade confidence and bootstrap gates, kept independent of final holdout."""
from __future__ import annotations
import numpy as np

def bootstrap_ci(values, statistic=np.mean, *, n_boot=2000, alpha=.05, seed=7):
    x=np.asarray(values,dtype=float); x=x[np.isfinite(x)]
    if len(x)<30: return {"ok":False,"n":int(len(x))}
    rng=np.random.default_rng(seed); idx=rng.integers(0,len(x),size=(int(n_boot),len(x)))
    stats=np.apply_along_axis(statistic,1,x[idx])
    lo,hi=np.quantile(stats,[alpha/2,1-alpha/2]); return {"ok":True,"n":int(len(x)),"estimate":float(statistic(x)),"lower":float(lo),"upper":float(hi)}

def edge_gate(challenger, baseline, *, min_samples=120, min_lower=0.0):
    c=np.asarray(challenger,dtype=float); b=np.asarray(baseline,dtype=float); n=min(len(c),len(b))
    if n<min_samples:return {"eligible":False,"reason":"insufficient_samples","samples":n}
    ci=bootstrap_ci(c[:n]-b[:n]); return {"eligible":bool(ci.get("ok") and ci["lower"]>min_lower),"samples":n,"ci95":ci}
