"""CLI for NOVA's deterministic point-in-time full-stack replay engine."""
from __future__ import annotations
import argparse, json
from pathlib import Path
import pandas as pd

from full_stack_replay import FullStackReplay
from dataset_contract import CORE_REQUIREMENTS, validate_manifest_index, require_valid_universe


def main(argv=None):
    ap = argparse.ArgumentParser(description="NOVA V15 deterministic full-stack PIT replay")
    ap.add_argument("--data-dir", default="data/historical")
    ap.add_argument("--manifest-index", default=None)
    ap.add_argument("--symbol", choices=["BTC", "ETH"], default="BTC")
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    ap.add_argument("--every-n-bars", type=int, default=24)
    ap.add_argument("--min-history", type=int, default=250)
    ap.add_argument("--output", default="reports/full_stack_replay.json")
    a = ap.parse_args(argv)
    root = Path(a.data_dir)
    files = {p.name: p for p in root.glob("*.csv")}
    if a.manifest_index:
        gate = validate_manifest_index(a.manifest_index, requirements=CORE_REQUIREMENTS)
        require_valid_universe(gate, context="full-stack replay")
    def find(provider, symbol):
        candidates = [p for n,p in files.items() if provider in n and symbol.replace('/','_') in n]
        if not candidates:
            raise FileNotFoundError(f"no acquired file for {provider}:{symbol}")
        return candidates[0]
    names = {
        "BTCIRT": find("nobitex", "BTCIRT"), "BTCUSDT": find("nobitex", "BTCUSDT"),
        "ETHIRT": find("nobitex", "ETHIRT"), "ETHUSDT": find("nobitex", "ETHUSDT"),
        "USDTIRT": find("nobitex", "USDTIRT"),
    }
    frames = {k: pd.read_csv(v, parse_dates=["date"]) for k,v in names.items()}
    replay = FullStackReplay(frames, timeframe="60", symbol=a.symbol, horizon=24)
    result = replay.replay(start=a.start, end=a.end, every_n_bars=max(1,a.every_n_bars), min_history=a.min_history)
    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    Path(a.output).write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"status":result["status"],"rows":result["rows"],"output":a.output,"live_external_calls":result["live_external_calls"]}, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
