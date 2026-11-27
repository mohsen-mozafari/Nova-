# Real-data execution status

The project contains a real historical acquisition and walk-forward pipeline.
This build does **not** bundle fabricated market history and does not claim a
backtest result unless the provider data was actually downloaded and validated.

The current build environment has outbound DNS disabled for external APIs, so
live acquisition cannot be completed inside this container. Run on an internet-
connected host:

```bash
python run_real_research.py --start 2023-01-01 --end 2026-08-17 --resolution 60
```

The command performs:

1. Resumable, chunked historical acquisition.
2. Per-dataset validation, de-duplication, UTC normalization and SHA-256 manifesting.
3. Walk-forward, purged probability evaluation.
4. Locked time-split probability evaluation.
5. Strategy backtests with fees/slippage and end-of-data handling.
6. A JSON report under `reports/`.

A dataset is never treated as a valid performance sample when acquisition fails.
