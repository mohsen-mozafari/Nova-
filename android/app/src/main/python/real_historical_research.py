"""Run research on *real acquired* historical datasets only.

This module never fabricates missing data. It discovers normalized OHLCV files,
validates coverage/ordering, runs walk-forward probability diagnostics and
strategy backtests, and emits machine-readable reports.
"""
from __future__ import annotations
import argparse, json
from pathlib import Path
import pandas as pd
from backtester import Backtester
from risk_manager import RiskConfig
from strategy import STRATEGIES
from probability_scorer import ProbabilityScorer, three_way_split


def load_dataset(path: Path) -> pd.DataFrame:
    df=pd.read_csv(path, parse_dates=["date"])
    required={"date","open","high","low","close","volume"}
    missing=required-set(df.columns)
    if missing: raise ValueError(f"{path}: missing columns {sorted(missing)}")
    df["date"]=pd.to_datetime(df["date"], utc=True, errors="coerce")
    if df["date"].isna().any(): raise ValueError(f"{path}: invalid timestamps")
    df=df.sort_values("date").drop_duplicates("date").reset_index(drop=True)
    if not df["date"].is_monotonic_increasing: raise ValueError(f"{path}: dates not increasing")
    return df


def run_probability(df: pd.DataFrame, horizon: int, folds: int, min_train: int) -> dict:
    # Research protocol: three-way split + purge, walk-forward development on the
    # development slice, then a single locked final-test evaluation. The final test
    # is never used by this function for feature/horizon/model selection.
    scorer=ProbabilityScorer(horizon=horizon)
    train_df, validation_df, final_test_df = three_way_split(df, horizon=horizon)
    wf=scorer.walk_forward_validate(train_df, n_folds=folds, min_train_size=min_train)
    fit=scorer.fit(train_df, test_size=0.2, calibrate=True)
    final=scorer.evaluate_final_test(final_test_df)
    return {
        "protocol": "three_way_purged_walk_forward_locked_final_test",
        "walk_forward":wf,
        "development_fit":fit,
        "locked_split":fit,
        "validation_rows":len(validation_df),
        "final_test":final,
        "final_test_locked":True,
    }


def run_strategies(df: pd.DataFrame, symbol: str = "", strategy_filter: str | None = None) -> dict:
    out={}
    names = [strategy_filter] if strategy_filter else list(STRATEGIES)
    for name in names:
        cls = STRATEGIES[name]
        try:
            bt=Backtester(df, cls(), RiskConfig(account_balance=1_000_000), allow_short=False, symbol=symbol or None)
            out[name]=bt.run()
        except Exception as exc:
            out[name]={"status":"error","error":str(exc)}
    return out


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data/historical")
    ap.add_argument("--output", default="reports/real_historical_report.json")
    ap.add_argument("--horizon", type=int, default=24)
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--min-train", type=int, default=500)
    ap.add_argument("--skip-strategies", action="store_true")
    ap.add_argument("--skip-probability", action="store_true")
    a=ap.parse_args()
    root=Path(a.data_dir)
    files=sorted(root.glob("*.csv"))
    if not files:
        raise SystemExit(f"No acquired CSV files found in {root}. Run acquire_core_history.py first.")
    report={"status":"ok","data_dir":str(root),"datasets":{}}
    for f in files:
        if f.name.startswith("manifest"):
            continue
        try:
            df=load_dataset(f)
            item={"rows":len(df),"start":df.date.iloc[0].isoformat(),"end":df.date.iloc[-1].isoformat()}
            if not a.skip_probability:
                item["probability_research"]=run_probability(df,a.horizon,a.folds,a.min_train)
            if not a.skip_strategies:
                item["strategy_backtests"]=run_strategies(df, f.stem)
            report["datasets"][f.name]=item
        except Exception as exc:
            report["datasets"][f.name]={"status":"error","error":str(exc)}
    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    Path(a.output).write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    print(json.dumps({"datasets":len(report["datasets"]),"output":a.output},ensure_ascii=False))

if __name__=="__main__": main()
