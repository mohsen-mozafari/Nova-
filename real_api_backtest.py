"""One-command real-market acquisition + reproducible research backtest.

The command uses only the project's public historical providers, stores an acquisition
manifest, validates coverage, runs OOS probability diagnostics and strategy backtests,
and reruns execution under cost-stress multipliers. It never uses current news as a
historical feature and never claims profitability from an unavailable dataset.
"""
from __future__ import annotations
import argparse, json, os
from pathlib import Path
import pandas as pd
from historical_data_engine import AcquisitionSpec, acquire, write_manifest_index
from dataset_contract import CORE_REQUIREMENTS, expected_specs, validate_manifest_index, require_valid_universe
from real_historical_research import load_dataset, run_probability, run_strategies

CORE = [
    ("nobitex", "BTCUSDT", "60"), ("nobitex", "BTCIRT", "60"),
    ("nobitex", "ETHUSDT", "60"), ("nobitex", "ETHIRT", "60"),
    ("nobitex", "USDTIRT", "60"),
    ("tse", "عیار", "1d"), ("commodity", "سیلور", "1d"),
    ("yahoo", "GC=F", "1d"), ("yahoo", "SI=F", "1d"), ("yahoo", "DX-Y.NYB", "1d"),
]


def _stress_results(df, symbol, strategy_filter=None):
    # Base Backtester cost is resolved through cost_model. Stress via env override
    # is intentionally scoped and restored so the report records the exact prior.
    from strategy import STRATEGIES
    from risk_manager import RiskConfig
    from backtester import Backtester
    results = {}
    names = [strategy_filter] if strategy_filter else list(STRATEGIES)
    for mult in (1.0, 1.5, 2.0, 2.75):
        one = {}
        for name in names:
            import re
            key = "TRADINGBOT_COST_BPS_" + re.sub(r"[^A-Z0-9]+", "_", symbol.upper()).strip("_")
            old = os.environ.get(key)
            try:
                from cost_model import round_trip_cost_bps
                base = round_trip_cost_bps(symbol)
                os.environ[key] = str(base * mult)
                bt = Backtester(df, STRATEGIES[name](), RiskConfig(account_balance=1_000_000), symbol=symbol)
                one[name] = bt.run()
            except Exception as exc:
                one[name] = {"status": "error", "error": str(exc)}
            finally:
                if old is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = old
        results[f"x{mult:g}"] = one
    return results


def build_parser():
    p = argparse.ArgumentParser(description="Acquire real historical data and run reproducible NOVA research backtests")
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--resolution", default="60")
    p.add_argument("--output-dir", default="data/historical")
    p.add_argument("--report", default="reports/real_api_backtest.json")
    p.add_argument("--skip-tse", action="store_true")
    p.add_argument("--skip-global", action="store_true")
    p.add_argument("--skip-probability", action="store_true")
    p.add_argument("--skip-strategies", action="store_true")
    p.add_argument("--strategy", default=None)
    p.add_argument("--request-timeout", type=float, default=8.0)
    p.add_argument("--max-retries", type=int, default=1)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    specs = [(p,s,r) for p,s,r in CORE if not (a.skip_tse and p in {"tse", "commodity"}) and not (a.skip_global and p == "yahoo")]
    manifests=[]; acquired=[]
    for provider, symbol, resolution in specs:
        spec = AcquisitionSpec(provider, symbol, a.start, a.end, resolution, request_timeout=a.request_timeout, max_retries=a.max_retries)
        try:
            _, manifest, path = acquire(spec, a.output_dir)
            manifests.append(manifest)
            acquired.append((symbol, path))
        except Exception as exc:
            acquired.append((symbol, None, str(exc)))
    out = {"status":"running", "requested":{"start":a.start,"end":a.end,"resolution":a.resolution}, "datasets":{}, "acquisition_failures":[], "processing_failures":[]}
    contract = expected_specs(skip_tse=a.skip_tse, skip_global=a.skip_global)
    for item in acquired:
        symbol, path = item[0], item[1]
        if path is None:
            out["acquisition_failures"].append({"symbol":symbol,"error":item[2]})
            continue
        try:
            df = load_dataset(path)
            rec = {
                "rows": len(df), "start": df.date.iloc[0].isoformat(), "end": df.date.iloc[-1].isoformat(),
                "duration_days": round((df.date.iloc[-1]-df.date.iloc[0]).total_seconds()/86400,2),
            }
            if not a.skip_probability and len(df) >= 250:
                rec["probability_research"] = run_probability(df, horizon=24 if str(symbol).upper() in {"BTCUSDT","BTCIRT","ETHUSDT","ETHIRT","USDTIRT"} else 5, folds=5, min_train=min(500, max(150, len(df)//3)))
            if not a.skip_strategies:
                rec["strategy_backtests"] = run_strategies(df, symbol, strategy_filter=a.strategy) if "strategy_filter" in run_strategies.__code__.co_varnames else run_strategies(df, symbol)
                rec["cost_stress"] = _stress_results(df, symbol, a.strategy)
            out["datasets"][path.name] = rec
        except Exception as exc:
            out["datasets"][path.name] = {"status":"error","error":str(exc)}
            out["processing_failures"].append({"path": path.name, "error": str(exc)})
    out["manifest_index"] = str(write_manifest_index(manifests, Path(a.output_dir)/"manifest_index.json"))
    out["dataset_contract"] = {"requirements": [r.__dict__ for r in contract]}
    gate = validate_manifest_index(out["manifest_index"], requirements=contract)
    out["dataset_contract"]["gate"] = gate
    if out["acquisition_failures"]:
        out["status"] = "blocked_acquisition_failures"
    elif out["processing_failures"]:
        out["status"] = "blocked_processing_failures"
    elif not gate.get("ok"):
        out["status"] = "blocked_incomplete_universe"
    else:
        out["status"] = "ok"
    Path(a.report).parent.mkdir(parents=True, exist_ok=True)
    Path(a.report).write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"status":out["status"],"datasets":len(out["datasets"]),"failures":len(out["acquisition_failures"]),"report":a.report}, ensure_ascii=False))
    return 0 if out["status"] == "ok" and out["datasets"] and not out["processing_failures"] else 2

if __name__ == "__main__":
    raise SystemExit(main())
