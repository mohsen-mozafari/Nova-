# NOVA V15.5.0 — Research/Execution/Provider Hardening

## Scope
This release hardens the remaining research, provider, AI, portfolio and execution boundaries without enabling real-money trading.

## Changes
- Canonical provider health uses the current Nobitex API host.
- Shared provider runtime adds rate limiting and circuit breaking for one-shot public market snapshots.
- AI request deadlines are total-deadline bounded across retries and Gemini two-stage grounding/structured calls.
- Calendar uncertainty is fail-closed for paper entries.
- Portfolio equity no longer silently drops open positions with missing marks.
- Context-aware source trust is persisted and consumed by decision arbitration.
- Economic events carry surprise/severity/decay metadata.
- Prediction lifecycle is enriched with model/data/calendar/news/AI provenance fields and resolved predictions are immutable.
- Execution transitions use an explicit state machine and persisted lifecycle state.
- Ablation runs preserve identical sample ordering across variants.
- Statistical bootstrap gates are available for conservative challenger promotion.
- No live-order path is enabled; all changes remain research/paper/shadow-safe.

## Verification
- Full test suite: 346 passed.
- Python compileall: passed.
