"""CLI for real historical market-data acquisition.

Examples:
  python fetch_historical.py nobitex --symbol BTCUSDT --start 2023-01-01 --end 2026-08-17 --resolution 60
  python fetch_historical.py yahoo --symbol GC=F --start 2023-01-01 --end 2026-08-17 --resolution 1d
  python fetch_historical.py tse --symbol عیار --start 2024-01-01 --end 2026-08-17

Importing this module has no side effects; the CLI runs only under __main__.
"""
import argparse
from historical_data_engine import AcquisitionSpec, acquire


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="TradingBot real historical data acquisition")
    p.add_argument("provider", choices=["nobitex", "yahoo", "tse"])
    p.add_argument("--symbol", required=True)
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--resolution", default="60")
    p.add_argument("--chunk-days", type=int, default=30)
    p.add_argument("--no-toman", action="store_true")
    p.add_argument("--output-dir", default="data/historical")
    return p


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    spec = AcquisitionSpec(provider=a.provider, symbol=a.symbol, start=a.start, end=a.end,
                           resolution=a.resolution, to_toman=not a.no_toman, chunk_days=a.chunk_days)
    df, manifest, path = acquire(spec, a.output_dir)
    print(f"dataset_id={manifest.dataset_id}")
    print(f"rows={manifest.rows} status={manifest.status} gaps={manifest.gaps}")
    print(f"range={manifest.actual_start} -> {manifest.actual_end}")
    print(f"csv={path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
