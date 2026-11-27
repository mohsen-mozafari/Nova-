"""CLI for NOVA V14 real historical backtest/validation.

Example:
  python run_market_research.py \
      --data data/historical/nobitex_BTCUSDT_x.csv \
      --symbol BTCUSDT \
      --strategy trend_follow_rsi \
      --horizon 24 \
      --folds 5 \
      --min-train 500 \
      --validation 250 \
      --final-test 500 \
      --report reports/BTCUSDT_v14.json

The command never downloads data. Acquire and hash real data first with
fetch_historical.py / historical_data_engine.py, then run this command.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from market_research_framework import ResearchConfig, build_validation_report, dataframe_fingerprint, locked_final_test, write_report
from research_lock import assert_matches, create_lock, read_lock
from real_historical_research import load_dataset


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="NOVA V14 point-in-time market research runner")
    p.add_argument("--data", required=True)
    p.add_argument("--symbol", default="")
    p.add_argument("--strategy", required=True)
    p.add_argument("--horizon", type=int, default=24)
    p.add_argument("--folds", type=int, default=5)
    p.add_argument("--min-train", type=int, default=500)
    p.add_argument("--validation", type=int, default=250)
    p.add_argument("--embargo", type=int, default=0)
    p.add_argument("--final-test", type=int, default=500)
    p.add_argument("--cost-bps", type=float, default=20.0)
    p.add_argument("--report", default="reports/nova_v14_research.json")
    p.add_argument("--lock", default="reports/final_test.lock.json")
    p.add_argument("--score-final", action="store_true")
    return p


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    df = load_dataset(Path(a.data))
    cfg = ResearchConfig(
        horizon_bars=a.horizon, n_folds=a.folds, min_train_bars=a.min_train,
        validation_bars=a.validation, embargo_bars=a.embargo,
        final_test_bars=a.final_test, cost_bps=a.cost_bps,
    )
    dataset_hash = dataframe_fingerprint(df)
    if a.score_final:
        lock = read_lock(a.lock)
        assert_matches(lock, dataset_hash=dataset_hash, cfg=cfg, strategy=a.strategy)
        result = locked_final_test(df, a.strategy, cfg, symbol=a.symbol)
        lock["status"] = "SCORED"
        lock["result_summary"] = {
            "net_profit": result["metrics"].get("net_profit"),
            "net_profit_pct": result["metrics"].get("net_profit_pct"),
            "max_drawdown_pct": result["metrics"].get("max_drawdown_pct"),
            "total_trades": result["metrics"].get("total_trades"),
        }
        Path(a.lock).write_text(json.dumps(lock, ensure_ascii=False, indent=2), encoding="utf-8")
        write_report(result, a.report)
        print(json.dumps({"mode": "locked_final_test", "report": a.report, "lock": a.lock}, ensure_ascii=False))
        return 0

    report = build_validation_report(df, strategy_name=a.strategy, cfg=cfg, symbol=a.symbol)
    write_report(report, a.report)
    create_lock(a.lock, dataset_hash=dataset_hash, cfg=cfg, strategy=a.strategy, dataset_end=report["dataset"]["end"])
    print(json.dumps({"mode": "development_oos", "report": a.report, "lock": a.lock, "dataset_hash": dataset_hash}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
