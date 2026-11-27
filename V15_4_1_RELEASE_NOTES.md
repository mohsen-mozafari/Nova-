# NOVA V15.4.1 — Final Hardening Release

Date: 2026-09-04

## Critical correctness fixes

- Point-in-time freshness now rejects future observations unconditionally.
- Closed-candle validation is fail-closed: closure must be explicitly present or provable from a supplied timeframe.
- Fixed the duplicated `PIT_DATA_DIR` assignment that ignored `TRADINGBOT_PIT_DATA_DIR`.
- Removed positional cross-market alignment from full-stack replay; time series are aligned by backward point-in-time timestamp matching.
- Multi-horizon aggregation now explicitly distinguishes directional consensus from a calibrated single-event probability. The aggregate is retained only for compatibility/audit and is not used as `probability_up` by the final decision engine.
- Execution-cost calibration no longer double-counts fees when a legacy `realized_cost_bps` field is already all-in; `total_realized_cost_bps` is preferred when available.
- Ayar and Silver are now represented as instrument-specific Iranian commodity funds in the calendar layer; both use the commodity-fund session window (pre-open 11:30, continuous from 11:45, close 18:00) with explicit approximate/provider provenance.
- AI quota reservation is serialized for concurrent in-process workers.
- External-AI evidence sanitizer explicitly rejects derived decision/model containers in addition to individual forbidden fields.

## Research semantics

- A model's `probability_up` remains tied to one target/horizon.
- Cross-horizon agreement is exposed as a directional consensus metric, not as a success probability.
- Analyst confidence from Gemini remains semantically distinct from probability of a profitable trade.

## Verification

- `python -m py_compile *.py` — PASS
- `pytest -q` — PASS (321 tests)
- Coverage — 78.15% line coverage
- Robustness/synthetic scenario audit — PASS as a software/research smoke test; results are not evidence of live-market profitability.

## External integration note

Live network calls to Nobitex, Iranian market providers, news providers, and Gemini were not executed in this local verification environment. The final project includes the existing integrations and point-in-time guards; a production sign-off still requires a controlled live/sandbox integration run using real credentials/data endpoints outside this offline test environment.
