# NOVA V14.1.1 — Final Hardening & Verification Report

## Scope

This release was produced from the supplied `NOVA_V14_1_0_FINAL_HARDENED_2026-08-18(1).zip` and reviewed as an integrated research/trading system. The changes target the previously identified P0/P1 integrity, provenance, AI-independence, learning, and cleanup issues without enabling live order execution.

## Critical fixes

- **PIT event store:** converted full-file overwrite semantics into append/upsert semantics keyed by immutable `event_id`; writes are atomic and locked, preserving unrelated historical events.
- **Point-in-time alignment:** removed hard-coded `2D` cross-market inference tolerances from the watchlist and unified signal paths. Alignment now derives maximum age from the actual timeframe.
- **Freshness discipline:** cross-market evidence is bounded by timeframe-derived tolerance rather than an arbitrary multi-day window.
- **Independent AI evidence:** the second-opinion packet can now contain compact raw market history and cross-market history while explicitly excluding model probabilities, bot scores, recommendations, risk gates and other bot-derived conclusions.
- **Decision provenance:** added a deterministic Raw → PIT → Feature → Model → AI → Risk → Decision provenance chain with parent-linked hashes and embedded snapshot provenance.
- **Prediction registry:** separated prediction lifecycle/outcome tracking from trade journaling, with atomic locked persistence.
- **Action semantics:** final decisions now expose machine-readable `LONG_ENTRY`, `LONG_EXIT`, or `NO_ACTION` while retaining existing Persian labels for compatibility.
- **Research validation:** added combinatorial PBO-style diagnostics plus probabilistic/deflated Sharpe diagnostics for research use. These are diagnostic tools and do not automatically promote models.
- **Embargo:** the evolutionary learner now supports a temporal embargo and activates it only when the chronology is valid and the dataset is large enough to preserve all required validation/promotion/holdout samples. Small or non-chronological fixtures are not silently destroyed.
- **Cleanup:** removed the empty `tests_unused` directory and generated `test_paper_state.json.breaker*` artifacts. Python caches are excluded from the release archive.

## Verification evidence

- `pytest -q` → **271 passed, 0 failed**.
- `python -m compileall -q .` → **passed**.
- Independent PIT append/upsert test → **passed**.
- Independent PIT as-of filtering test → **passed**.
- Independent stale cross-market alignment test → **passed**.
- Independent provenance snapshot/hash verification → **passed**.
- Independent prediction-registry create/resolve/list test → **passed**.
- Synthetic five-year evolutionary learner audit → **passed**.
- Synthetic four-asset watchlist integration (`عیار`, `سیلور`, `BTC`, `ETH`) → **passed** without live-network data.

## Files changed

`pit_event_store.py`, `data_fetcher.py`, `watchlist_analysis.py`, `unified_signal_provider.py`, `decision_snapshot.py`, `trade_journal.py`, `ai_second_opinion.py`, `decision_engine.py`, `evolutionary_learner.py`, `research_validation.py`, `VERSION.py`.

## Files added

`prediction_registry.py`, `provenance_chain.py`.

## Explicit non-goals / remaining limits

- No live order execution was added.
- No claim of profitability was inferred from the synthetic tests.
- Real-market feed quality, rate limits, current provider behavior, execution latency, and real slippage still require the later real-data/shadow phase requested by the project owner.
- PBO/PSR/DSR are research diagnostics; they are not by themselves a proof of tradability.

## Release status

**Software/research integrity: verified for the tested local environment.**

**Real-money trading readiness: not certified by this release.**
