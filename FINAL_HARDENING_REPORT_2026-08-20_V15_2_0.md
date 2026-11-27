# NOVA 15.2.0 — Final Hardening / Test & Evaluation Report

Date: 2026-08-20
Baseline release: NOVA 15.1.0 hardened package supplied by user
Final release: NOVA 15.2.0

## Executive result

The supplied project was modified in-place and re-tested after the hardening pass.

- Pytest: **296 passed, 0 failed**
- Python compileall: **passed**
- AST parse audit: **122 Python files, 0 parse errors**
- Import smoke: all newly/critically modified modules imported successfully
- Coverage: **77%** on the complete suite after changes (same overall range as the baseline; the important new modules are heavily covered)
- No live-trading capability was added.

## Critical fixes implemented

### P0 — Historical news integrity
1. Live RSS/NewsAPI providers remain forbidden in historical mode.
2. `as_of` is now included in news cache identity, preventing a cache created for one decision time from contaminating another.
3. Live-provider responses supplied with `as_of` are explicitly tagged as publication-filtered but **not historically availability-proven**; historical replay must use the immutable PIT event store.
4. PIT store filtering remains fail-closed on unknown/future availability timestamps.

### P0 — Cross-market alignment
`relative_strength_factor()` no longer falls back to independent `iloc[-lookback:]` windows when timestamp alignment fails. It now returns a neutral, zero-quality factor with an explicit alignment reason.

### P0 — Economic OOS evaluation
The previous row-by-row horizon-return proxy could count overlapping horizon outcomes as independent trades. Production model evaluation now uses `portfolio_backtester.backtest_long_only()`:

- stateful FLAT/LONG portfolio state
- no overlapping positions
- actual close prices
- explicit entry/exit decision points
- one round-trip cost per completed trade
- compounded equity
- max drawdown on compounded equity
- trade-level profit factor / win rate
- trade-level bootstrap only when enough independent trades exist

For backwards compatibility, callers that provide only `future_return` still receive a clearly labelled `legacy_future_return_proxy`; the project’s deployable model path provides real closes and therefore uses the event-driven evaluator.

### P0/P1 — Historical microstructure
Added `microstructure_store.py`, an append-only event store keyed by stable event identity and filtered by both event time and availability time. `NobitexStream` can optionally persist normalized order-book/trade events to this store.

This gives NOVA an actual historical microstructure storage path instead of leaving order-book features live-only.

### Data quality
Added `unified_data_quality.py` and strengthened `dataset_contract.py` with a hard Nobitex multi-bar gap gate. A high row count can no longer hide a large silent outage in 24/7 hourly data.

### Gemini model governance
Model selection is centralized in `runtime_config.GEMINI_MODEL` and is configuration-driven. The default was updated to `gemini-3.7-flash` for the August 2026 environment; explicit deployment pinning remains possible through `GEMINI_MODEL`. The legacy `gemini-2.5-flash` identifier is retained only for backwards compatibility.

## New regression tests

`test_release_15_2_hardening.py` covers:

- PIT news/cache behaviour
- strict cross-market fail-closed alignment
- non-overlapping portfolio trades
- historical microstructure availability filtering
- Nobitex gap rejection
- Gemini configuration pinning

## Independent integration checks

A synthetic 700-row hourly data set was passed through the calibrated model path. The resulting OOS report identified:

`event_driven_non_overlapping_long_only`

with:

`portfolio_realistic = True`

and:

`overlap_allowed = False`

No trade crossed the synthetic model's entry threshold in that particular run, so no synthetic profitability claim was made.

## Remaining production prerequisites

The release deliberately does **not** pretend to solve things that require authoritative external data or real fills:

1. The Iranian `سیلور` instrument is a Bursa commodity-market silver ETF, not generic international spot silver. The project therefore keeps an explicit provider/plugin contract and refuses to substitute `SI=F` or another unrelated price series.
2. Real historical microstructure must still be collected long enough to calibrate book/flow features.
3. TSE/Bursa queue, auction, limit and partial-fill behaviour should be calibrated from real execution/market data before capital deployment.
4. Cost/slippage models should be recalibrated from real fill logs.
5. Long walk-forward OOS, multiple-hypothesis controls, regime holdouts and statistical significance tests remain mandatory before declaring persistent alpha.

## Release scope

This package is a research/paper-trading hardened release. No live-order API, private trading credentials, or automatic capital deployment was introduced by this hardening pass.
