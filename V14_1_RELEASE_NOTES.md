# NOVA V14.1.0 — Research Integrity + Multi-Venue + Portfolio Foundation

This release builds on V14.0.1 and addresses the highest-risk research/data findings from the independent audit.

## Critical fixes

- Nobitex historical acquisition now respects the 500-candle response ceiling by subdividing requests to a safe candle window.
- Large unexplained under-fetches fail instead of silently advancing the checkpoint.
- Historical manifests now record expected rows and coverage ratio and mark sub-threshold Nobitex datasets as `incomplete`.
- Iranian silver/commodity sessions are separated from TSE sessions and use a dedicated configurable venue calendar.
- Watchlist source-quality classification no longer routes Iranian silver through the generic weekday `commodity` class.
- Execution simulation now includes explicit fee costs in total estimated transaction cost.
- External AI fail-open is now opt-in; default behavior is fail-closed.
- Provider arbitration now validates OHLCV payloads and can block large cross-provider price disagreement.

## New research capabilities

- `event_study.py`: point-in-time event study with forward-only returns and confidence intervals.
- `portfolio_allocator.py`: conservative signal-to-weight allocation with caps, liquidity and volatility adjustments, and explicit short control.
- `research_governance.holdout_integrity()`: locked-final-holdout integrity gate with dataset hash verification.

## Verification

- Full repository suite: **266 passed, 0 failed**.
- `compileall`: passed.
- Dedicated V14.1 regression subset: passed.
- Synthetic four-asset watchlist E2E: passed.
- Coverage: approximately **77%** statement coverage across the repository.

## Safety / limitations

- The project remains **paper/research only**. No live order path was added.
- No claim of real-market profitability is made.
- The Iranian Silver authoritative provider remains intentionally fail-closed until an explicit provider is configured; global silver futures are not used as a substitute for the local instrument.
- Execution remains a simulator rather than an exchange matcher.
