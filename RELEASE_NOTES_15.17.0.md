# NOVA 15.17.0 — Ranked Research Opportunities

## What changed
- Added a ranked opportunity board for عیار، سیلور، BTC and ETH.
- Each eligible long setup shows a conditional breakout trigger, ATR(14) invalidation level and two scenario targets from the same point-in-time OHLCV history used by the analysis engine.
- Opportunity priority is an evidence-quality ranking, not a profit probability.
- Stale/unverified quotes, weak data quality, extreme volatility, high event risk, unconfirmed trend and weak factor agreement block a setup.
- Bearish spot evidence is presented as a reason not to open a fresh long; no synthetic short recommendation is created.
- The final trade risk gate, paper-only mode and no-order-execution boundary are unchanged.

## Validation
Python regression tests and Android builds are required before this release is considered installable. A source commit or successful compile alone does not establish market edge or profitability.


## Android experience follow-up
- News: repeated headlines are grouped into events; the feed shows publisher breadth and a rule-based topic-impact summary for the selected asset. These estimates are explicitly uncalibrated and are not price forecasts or trading signals.
- Learning journal: readiness is shown separately for each symbol and horizon, counting only resolved observations with at least three raw factors. A pooled total can no longer look like a complete 100-sample dataset for every asset.
- Interface: market panels use a unified deep-emerald surface with restrained warm-bronze accents.
- Regression coverage includes grouped multi-publisher news events and the version metadata used by the Android package.
