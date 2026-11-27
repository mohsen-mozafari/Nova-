"""Research-only diagnostics: feature value, ablation, calibration and drift."""
from __future__ import annotations
import numpy as np
import pandas as pd


def feature_diagnostics(frame: pd.DataFrame, target_col: str, feature_cols: list[str]) -> pd.DataFrame:
    rows=[]
    if target_col not in frame.columns:
        raise ValueError(f"missing target column: {target_col}")
    y=pd.to_numeric(frame[target_col], errors="coerce")
    for name in feature_cols:
        if name not in frame.columns:
            continue
        x=pd.to_numeric(frame[name], errors="coerce")
        mask=x.notna() & y.notna()
        n=int(mask.sum())
        if n < 20:
            rows.append({"feature":name,"n":n,"correlation":None,"stability":None,"missing_rate":round(float(1-mask.mean()),4) if len(mask) else 1.0})
            continue
        corr=float(np.corrcoef(x[mask].to_numpy(), y[mask].to_numpy())[0,1]) if x[mask].nunique()>1 and y[mask].nunique()>1 else 0.0
        # Stability compares first/second half magnitude; it is descriptive, not a significance test.
        mid=n//2
        xv=x[mask].to_numpy(dtype=float)
        yv=y[mask].to_numpy(dtype=float)
        c1=float(np.corrcoef(xv[:mid],yv[:mid])[0,1]) if mid>5 and np.std(xv[:mid])>0 and np.std(yv[:mid])>0 else 0.0
        c2=float(np.corrcoef(xv[mid:],yv[mid:])[0,1]) if n-mid>5 and np.std(xv[mid:])>0 and np.std(yv[mid:])>0 else 0.0
        stability=max(0.0,1.0-abs(c1-c2))
        rows.append({"feature":name,"n":n,"correlation":round(corr,6),"stability":round(stability,6),"missing_rate":round(float(1-mask.mean()),4)})
    out=pd.DataFrame(rows).sort_values("correlation", key=lambda s:s.abs(), ascending=False) if rows else pd.DataFrame(columns=["feature","n","correlation","stability","missing_rate"])
    return out.reset_index(drop=True)


def ablation_matrix(frame: pd.DataFrame, groups: dict[str,list[str]], evaluator) -> dict:
    """Evaluate feature groups on the same frame/evaluator; no automatic promotion."""
    out={}
    for name, cols in groups.items():
        missing=[c for c in cols if c not in frame.columns]
        if missing:
            out[name]={"status":"skipped","missing":missing}
            continue
        try:
            result=evaluator(frame[cols].copy())
            out[name]={"status":"ok","columns":list(cols),"result":result}
        except Exception as exc:
            out[name]={"status":"failed","error":str(exc)[:500]}
    return out


def drift_level(score: float, *, warning=0.10, high=0.20, critical=0.35) -> str:
    x=abs(float(score))
    if x >= critical: return "critical"
    if x >= high: return "high"
    if x >= warning: return "warning"
    return "normal"


def counterfactual_uplift(outcomes: dict, chosen: str) -> dict:
    """Compare realized chosen action with BUY/SELL/HOLD counterfactuals."""
    chosen_key=str(chosen).upper()
    if chosen_key not in outcomes or outcomes.get(chosen_key) is None:
        return {"status":"missing_chosen_outcome"}
    chosen_ret=float(outcomes[chosen_key])
    peers={k:float(v) for k,v in outcomes.items() if v is not None}
    best_action=max(peers,key=peers.get) if peers else None
    return {"status":"ok","chosen_action":chosen_key,"chosen_return_pct":chosen_ret,
            "best_counterfactual":best_action,"best_return_pct":peers.get(best_action),
            "opportunity_cost_pct":round(float(peers.get(best_action,chosen_ret)-chosen_ret),6) if best_action else 0.0}
