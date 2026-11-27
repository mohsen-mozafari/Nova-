"""Research validation utilities: calibration, regime-aware diagnostics and stress tests."""
from __future__ import annotations
import math
from statistics import NormalDist
import numpy as np
import pandas as pd
import os

_USE_NUMPY_ML = os.environ.get("NOVA_USE_NUMPY_ML", "0").strip().lower() in {"1", "true", "yes"}
if not _USE_NUMPY_ML:
    try:
        from sklearn.metrics import brier_score_loss
    except ImportError:
        from android_ml_compat import brier_score_loss
else:
    from android_ml_compat import brier_score_loss

def reliability_table(y_true, probs, bins=10):
    y=np.asarray(y_true); p=np.asarray(probs,dtype=float)
    rows=[]
    edges=np.linspace(0,1,bins+1)
    for lo,hi in zip(edges[:-1],edges[1:]):
        mask=(p>=lo)&((p<hi) if hi<1 else (p<=hi))
        if mask.any(): rows.append({"bin_low":round(float(lo),3),"bin_high":round(float(hi),3),"n":int(mask.sum()),"predicted":round(float(p[mask].mean()),4),"actual":round(float(y[mask].mean()),4),"gap":round(float(abs(p[mask].mean()-y[mask].mean())),4)})
    return rows

def expected_calibration_error(y_true, probs, bins=10):
    rows=reliability_table(y_true,probs,bins); n=sum(r["n"] for r in rows) or 1
    return float(sum(r["n"]*r["gap"] for r in rows)/n)

def brier_skill_score(y_true, probs):
    y=np.asarray(y_true); p=np.asarray(probs,dtype=float)
    if len(y)==0: return None
    base=max(float(y.mean()),1-float(y.mean()))
    baseline=np.mean((y-base)**2)
    brier=brier_score_loss(y,p)
    return None if baseline == 0 else float(1-brier/baseline)

def block_bootstrap_returns(returns, n_iter=500, block=10, seed=42):
    r=np.asarray(returns,dtype=float); r=r[np.isfinite(r)]
    if len(r)<2: return {"status":"insufficient_data"}
    rng=np.random.default_rng(seed); stats=[]
    for _ in range(int(n_iter)):
        idx=[]
        while len(idx)<len(r): idx.extend((rng.integers(0,len(r),size=block)+np.arange(block))%len(r))
        sample=r[np.asarray(idx[:len(r)])]
        stats.append(float(sample.mean()))
    return {"status":"ok","mean":float(np.mean(stats)),"p05":float(np.quantile(stats,.05)),"p50":float(np.quantile(stats,.5)),"p95":float(np.quantile(stats,.95)),"iterations":len(stats)}


def bootstrap_metric_ci(values, *, statistic="mean", n_iter=2000, seed=42, alpha=0.05) -> dict:
    """Bootstrap CI for a metric; intended for research diagnostics, not production gating alone."""
    x=np.asarray(values,dtype=float); x=x[np.isfinite(x)]
    if len(x)<20: return {"status":"insufficient_data","n":int(len(x))}
    rng=np.random.default_rng(seed); stats=[]
    fn=np.mean if statistic=="mean" else np.median
    for _ in range(int(n_iter)):
        sample=rng.choice(x,size=len(x),replace=True); stats.append(float(fn(sample)))
    point=float(fn(x)); lo=float(np.quantile(stats,alpha/2)); hi=float(np.quantile(stats,1-alpha/2))
    return {"status":"ok","n":int(len(x)),"point":point,"ci_low":lo,"ci_high":hi,"alpha":alpha,"statistic":statistic}

def edge_significance(returns, *, min_samples=50, block=5) -> dict:
    """Conservative sign/mean edge diagnostic with block bootstrap.

    A trade stream is considered economically promising only when the lower
    confidence bound of mean net return is above zero. This does not replace
    proper OOS validation, but it prevents a few lucky trades from being
    promoted as a proven edge.
    """
    r=np.asarray(returns,dtype=float); r=r[np.isfinite(r)]
    if len(r)<min_samples: return {"status":"insufficient_data","n":int(len(r))}
    boot=block_bootstrap_returns(r,n_iter=2000,block=max(2,int(block)),seed=42)
    return {"status":"ok","n":int(len(r)),"mean":float(np.mean(r)),"lower_bound":float(boot["p05"]),"upper_bound":float(boot["p95"]),"positive_mean":bool(boot["p05"]>0)}


def calibration_diagnostics(y_true, probs, *, bins=10, n_bootstrap=1000, seed=42) -> dict:
    """Return calibration intercept/slope, ECE/MCE and a bootstrap CI for ECE."""
    if _USE_NUMPY_ML:
        from android_ml_compat import LogisticRegression
    else:
        try:
            from sklearn.linear_model import LogisticRegression
        except ImportError:
            from android_ml_compat import LogisticRegression
    y=np.asarray(y_true,dtype=int); p=np.clip(np.asarray(probs,dtype=float),1e-6,1-1e-6)
    out={"n":int(len(y)),"ece":None,"mce":None,"intercept":None,"slope":None,"ece_ci_low":None,"ece_ci_high":None}
    if len(y)==0 or len(np.unique(y))<2: return out
    rel=reliability_table(y,p,bins)
    out["ece"]=expected_calibration_error(y,p,bins)
    out["mce"]=float(max((r["gap"] for r in rel), default=0.0))
    z=np.log(p/(1-p)).reshape(-1,1)
    try:
        lr=LogisticRegression(solver="lbfgs",max_iter=1000).fit(z,y)
        out["intercept"]=float(lr.intercept_[0]); out["slope"]=float(lr.coef_[0,0])
    except Exception:
        pass
    if len(y)>=40 and n_bootstrap>0:
        rng=np.random.default_rng(seed); vals=[]
        for _ in range(int(n_bootstrap)):
            idx=rng.integers(0,len(y),len(y)); vals.append(expected_calibration_error(y[idx],p[idx],bins))
        out["ece_ci_low"]=float(np.quantile(vals,0.025)); out["ece_ci_high"]=float(np.quantile(vals,0.975))
    return out


def combinatorial_pbo(strategy_returns: pd.DataFrame, *, embargo: int = 0) -> dict:
    """CSCV-style approximation of Probability of Backtest Overfitting.

    Rows are chronological returns and columns are candidate strategies/models.
    The history is divided into >=4 contiguous slices; all half-slice test
    combinations are evaluated. For each split the in-sample winner is ranked
    on the complementary OOS set. PBO is the fraction of splits where that
    winner falls below the median OOS rank.
    """
    x = strategy_returns.apply(pd.to_numeric, errors="coerce").dropna(how="all")
    if x.shape[0] < 40 or x.shape[1] < 2:
        return {"status": "insufficient_data", "n_periods": int(x.shape[0]), "n_strategies": int(x.shape[1])}
    n = len(x)
    n_slices = max(4, min(10, n // 20))
    edges = np.linspace(0, n, n_slices + 1, dtype=int)
    blocks = [x.iloc[edges[i]:edges[i+1]] for i in range(n_slices) if edges[i+1] > edges[i]]
    S = len(blocks)
    if S < 4:
        return {"status": "insufficient_data", "n_periods": int(n), "slices": int(S)}
    from itertools import combinations
    half = S // 2
    emb = max(0, int(embargo))
    outcomes = []
    for test_idx in combinations(range(S), half):
        test_set = set(test_idx)
        train_idx = [i for i in range(S) if i not in test_set]
        train_parts = []
        test_parts = []
        for i in train_idx:
            part = blocks[i]
            if emb:
                mask = np.ones(len(part), dtype=bool)
                for j in test_idx:
                    t = blocks[j]
                    lo_pos = int(x.index.get_indexer([t.index.min()])[0])
                    hi_pos = int(x.index.get_indexer([t.index.max()])[0])
                    part_pos = x.index.get_indexer(part.index)
                    mask &= ~((part_pos >= lo_pos - emb) & (part_pos <= hi_pos + emb))
                if mask.any():
                    train_parts.append(part.loc[mask])
            else:
                train_parts.append(part)
        for i in test_idx:
            test_parts.append(blocks[i])
        if not train_parts or not test_parts:
            continue
        train = pd.concat(train_parts)
        test = pd.concat(test_parts)
        train_scores = train.mean(axis=0, skipna=True)
        winner = train_scores.idxmax()
        test_scores = test.mean(axis=0, skipna=True)
        if winner not in test_scores.index or not np.isfinite(test_scores[winner]):
            continue
        rank_percentile = float((test_scores < test_scores[winner]).mean())
        outcomes.append(rank_percentile)
    if not outcomes:
        return {"status": "insufficient_splits", "n_periods": int(n), "slices": int(S)}
    return {
        "status": "ok",
        "splits": len(outcomes),
        "slices": S,
        "combinations": int(math.comb(S, half)),
        "oos_winner_below_median_rate": float(np.mean(np.asarray(outcomes) < 0.5)),
        "median_oos_rank_percentile": float(np.median(outcomes)),
        "pbo": float(np.mean(np.asarray(outcomes) < 0.5)),
        "embargo_rows": emb,
        "method": "CSCV_approx_half_combinations",
    }


def probabilistic_sharpe_ratio(returns, *, benchmark_sharpe: float = 0.0, periods_per_year: float | None = None, frequency: str | None = None) -> dict:
    """Probabilistic Sharpe Ratio under the standard skew/kurtosis correction."""
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    n = len(r)
    if n < 30 or np.std(r, ddof=1) <= 0:
        return {"status": "insufficient_data", "n": int(n)}
    if periods_per_year is None:
        freq_map = {"daily":252.0, "1d":252.0, "hourly":8760.0, "1h":8760.0, "30m":17520.0, "15m":35040.0, "5m":105120.0, "minute":525600.0}
        periods_per_year = freq_map.get(str(frequency or "daily").lower(), 252.0)
    sr = float(np.mean(r) / np.std(r, ddof=1) * np.sqrt(float(periods_per_year)))
    skew = float(pd.Series(r).skew())
    kurt = float(pd.Series(r).kurt())  # excess kurtosis
    denom = np.sqrt(max(1e-12, 1 - skew * sr / np.sqrt(n) + ((kurt + 2) / 4.0) * (sr ** 2) / n))
    z = (sr - float(benchmark_sharpe)) * np.sqrt(max(1.0, n - 1.0)) / denom
    try:
        from math import erf, sqrt
        probability = 0.5 * (1.0 + erf(z / sqrt(2.0)))
    except Exception:
        probability = None
    return {"status": "ok", "n": int(n), "sharpe": sr, "skew": skew, "excess_kurtosis": kurt,
            "benchmark_sharpe": float(benchmark_sharpe), "periods_per_year": float(periods_per_year),
            "frequency": frequency or "daily", "probability_superior": probability}


def multiple_testing_adjusted_psr(returns, *, n_trials: int = 1, benchmark_sharpe: float = 0.0, periods_per_year: float | None = None, frequency: str | None = None) -> dict:
    """Conservative family-wise adjustment of PSR; not a claim of exact DSR."""
    psr = probabilistic_sharpe_ratio(returns, benchmark_sharpe=benchmark_sharpe, periods_per_year=periods_per_year, frequency=frequency)
    if psr.get("status") != "ok":
        return psr
    trials = max(1, int(n_trials))
    p = float(psr["probability_superior"])
    single_test_p = max(0.0, min(1.0, 1.0 - p))
    adjusted_p = min(1.0, single_test_p * trials)
    psr["n_trials"] = trials
    psr["deflated_probability"] = 1.0 - adjusted_p
    psr["multiple_testing_adjustment"] = "Bonferroni family-wise conservative PSR adjustment"
    psr["method_name"] = "multiple_testing_adjusted_psr"
    return psr


def approximate_deflated_sharpe_ratio(returns, *, n_trials: int = 1, periods_per_year: float | None = None, frequency: str | None = None) -> dict:
    """Approximate DSR-style probability using an expected-maximum-Sharpe threshold.

    This is intentionally labeled approximate: the exact DSR depends on the effective
    number of trials and the dependence structure among trials, which this standalone
    function cannot infer. It is therefore a diagnostic, not a promotion gate.
    """
    psr = probabilistic_sharpe_ratio(returns, benchmark_sharpe=0.0, periods_per_year=periods_per_year, frequency=frequency)
    if psr.get("status") != "ok":
        return psr
    trials = max(1, int(n_trials))
    if trials <= 1:
        psr["expected_max_sharpe"] = 0.0
        psr["deflated_probability"] = psr["probability_superior"]
        psr["method_name"] = "approximate_dsr"
        return psr
    try:
        # The standard-library NormalDist avoids a SciPy runtime dependency
        # on Android while preserving the expected-maximum-Sharpe approximation.
        normal = NormalDist()
        euler_gamma = 0.5772156649015329
        z1 = float(normal.inv_cdf(1.0 - 1.0 / trials))
        z2 = float(normal.inv_cdf(1.0 - 1.0 / (trials * np.e)))
        # Under the standard normal benchmark approximation, SE(SR) ~ 1/sqrt(n).
        se = 1.0 / np.sqrt(max(1.0, float(psr["n"] - 1)))
        expected_max = se * ((1.0 - euler_gamma) * z1 + euler_gamma * z2)
        threshold = float(expected_max)
        deflated = probabilistic_sharpe_ratio(returns, benchmark_sharpe=threshold, periods_per_year=periods_per_year, frequency=frequency)
        psr["expected_max_sharpe"] = threshold
        psr["deflated_probability"] = deflated.get("probability_superior")
        psr["method_name"] = "approximate_dsr"
        psr["warning"] = "Approximation assumes an iid-style effective trial structure; use the research ledger for true trial accounting."
    except Exception as exc:
        psr["expected_max_sharpe"] = None
        psr["deflated_probability"] = None
        psr["method_name"] = "approximate_dsr_unavailable"
        psr["warning"] = str(exc)
    return psr


# Backward compatibility for callers written against the old name.
def deflated_sharpe_ratio(returns, *, n_trials: int = 1, benchmark_sharpe: float = 0.0, periods_per_year: float | None = None, frequency: str | None = None) -> dict:
    out = approximate_deflated_sharpe_ratio(returns, n_trials=n_trials, periods_per_year=periods_per_year, frequency=frequency)
    if benchmark_sharpe:
        out["requested_benchmark_sharpe"] = float(benchmark_sharpe)
    return out
