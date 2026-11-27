# NOVA V15.3.0 — Final Hardening & Verification Report

Date: 2026-09-04

## Verdict

NOVA V15.3.0 is materially more research-safe than V15.2.0. The release is suitable for continued historical research, shadow/paper operation, and controlled model development. It is **not** represented as a guarantee of profitability and remains **not authorized for real-money automated execution**.

## Changes implemented

1. Crash-safe historical acquisition: each Nobitex chunk is persisted and fsynced before the checkpoint cursor advances; checkpoint chunks are hash-verified on resume. Legacy cursor-only checkpoints are rejected for resume instead of risking silent history loss.
2. Dataset-manifest gates: failed/incomplete statuses, coverage deficiencies, Nobitex gaps, missing artifacts and SHA-256 mismatches now fail closed. Artifact paths are portable relative paths.
3. PIT event integrity: future factual events are excluded from as-of queries; only explicitly scheduled future events are admissible. Logical event identity no longer depends on availability timestamp, which is treated as revision/availability metadata.
4. Timezone robustness: event-risk parsing handles both naive and timezone-aware timestamps safely.
5. Spot action semantics: SELL/EXIT is never interpreted as a synthetic short. Realized spot exit P&L requires an existing long; short calculations remain explicit counterfactual diagnostics.
6. Development-vs-final separation: horizon health, horizon weighting and champion promotion now use development walk-forward selection metrics. Locked final-test performance is report-only and cannot promote a model.
7. Frequency-aware statistics: PSR/Sharpe diagnostics support explicit periods-per-year/frequency. The old DSR function now exposes an explicit approximate DSR-style diagnostic rather than falsely presenting a Bonferroni correction as exact DSR.
8. Research governance: an append-only, hash-addressed experiment ledger records dataset hash, code version, config hash, candidate and evaluation periods for explicit training runs.
9. Benchmark annualization is configurable rather than hard-coded to daily 252-period assumptions.

## Verification evidence

- Full test suite: **306 passed, 0 failed**.
- Focused hardening/regression suite: **27 passed, 0 failed** after the final changes.
- Python compilation: `python -m compileall -q .` — passed.
- Coverage run: **78% overall line coverage** on the current repository.
- Synthetic end-to-end model exercise: 600 hourly observations successfully traversed calibrated model fitting, development selection metrics, horizon orchestration, approximate DSR diagnostic, frequency-aware benchmark metrics and research-ledger persistence.
- Dedicated regression tests cover checkpoint durability/resume, datetime-indexed PBO embargo, frequency-aware PSR, manifest failure/hash gates, PIT future-event semantics, timezone-safe event risk, spot SELL semantics, horizon promotion isolation and ledger deduplication.

## Important residual risks

- Live provider contract checks require execution in a network-enabled deployment environment; this audit did not claim successful direct access from the isolated build environment.
- Execution simulation still needs calibration from real fills before any real-money deployment.
- Iranian exchange microstructure (auction/queue/partial fill/limits/stops) needs venue-specific empirical calibration.
- Probability calibration must continue to be monitored out of sample by asset, horizon and regime.
- The experiment ledger is integrated with explicit training runs, but long-term governance still benefits from operational retention and immutable storage outside the local runtime filesystem.
- No claim is made that NOVA has statistically proven persistent alpha without a sufficiently large, independent, point-in-time real dataset and a locked final evaluation.

## External dependency notes

Current Nobitex documentation still exposes public market-data and WebSocket sections; production deployments must continue to run provider-contract tests against the live service before accepting a dataset as authoritative.

Google's current Gemini API documentation states that the Free Tier has limited access/rate limits and that content in the free tier may be used to improve Google's products; paid tiers provide higher limits and different data-use terms. NOVA therefore keeps Gemini as a challenger rather than a source of truth.
