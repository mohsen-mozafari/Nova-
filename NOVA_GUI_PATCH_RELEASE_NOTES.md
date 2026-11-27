# NOVA V15.5.0 — GUI Patch 1

## Added
- A Streamlit local dashboard with Persian/RTL layout.
- A Tkinter desktop launcher with start/open/stop/log-folder actions.
- Windows setup, daily start and guarded stop scripts.
- Read-only overview of local Paper Portfolio state files.
- Watchlist analysis screen connected to the existing NOVA four-asset pipeline.
- Synthetic demo mode kept clearly separated from real provider data and prevented from writing into the real journal.
- Backtest page delegated to the pre-existing `bot.run_backtest` implementation.
- Journal browsing and manual outcome registration delegated to `trade_journal`.
- Explicit outcome learning action delegated to the existing learning pipeline.
- Champion model registry browser and read-only provider health checks.
- Environment variable example and installation/runbook documentation.

## Core changes
- `watchlist_analysis.py` now attaches the existing `FinalDecision` dataclass output to `report.metadata["final_decision"]` for UI/API consumers. It does not change the scoring or risk logic.
- The GUI adapter suppresses a placeholder 0.5 probability when the model metadata says the model is not fitted. Uncalibrated model output is labelled separately.
- No previous modules, tests, CLI runners or state files were removed.
- `PAPER_ONLY` remains enabled; no live order path was introduced.

## Validation
- Existing baseline before patch: 346 tests passed.
- After patch: 353 tests passed.
- `python -m compileall -q .`: passed.
- Import smoke: 96 non-test Python modules imported without error.
- Synthetic Watchlist smoke: 4/4 instruments returned reports; no journal writes.
- Synthetic backtest smoke: existing backtester executed and returned metrics. This is a software smoke test, not market-performance evidence.
- Live provider integration: not verified in this build environment.
- Streamlit installation/desktop GUI runtime: not verified in this build environment because outbound DNS/PyPI access was unavailable.
- Windows 11 BAT/PowerShell launcher: source provided but not executed on Windows in this environment.
