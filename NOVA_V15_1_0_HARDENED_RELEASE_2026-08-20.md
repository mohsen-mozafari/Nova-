# NOVA V15.1.0 — Hardened Release

Release date: 2026-08-20

## Validation

- Pytest: **290 passed, 0 failed**
- Python compileall: **PASS**
- FullStackReplay offline smoke: **PASS**
- Watchlist four-asset strict smoke: **PASS**
- Live external API calls during tests: **none required**

## Critical fixes

1. **Model-vintage / Point-in-Time governance**
   - Model Registry now records `training_start`, `training_end`, `label_end`, and `model_available_at`.
   - Promoted Champions are archived under `state/model_history/` for historical selection.
   - Historical replay can request `score_champion_latest(..., as_of=...)` and only receives a model whose complete vintage was available by that timestamp.
   - Legacy Champion manifests without auditable PIT metadata are rejected from historical replay instead of being applied to the past.

2. **Unified Replay -> DecisionEngine path**
   - FullStackReplay now sends replay evidence through the same `DecisionEngine` contract used by live/paper decisions.
   - Replay output exposes decision contract, decision id, risk gate and decision confidence.
   - The old heuristic action path is retained only as dead compatibility code and is no longer used by the normal replay path.

3. **Fail-closed mandatory watchlist**
   - Strict watchlist mode now validates the complete four-asset universe before AI/journal/final decision stages.
   - Partial universe is blocked rather than silently producing a decision from surviving assets.
   - Non-strict mode is explicitly observation-only.

4. **AI trust gating**
   - Gemini/AI opinions may still be logged and displayed before calibration, but they receive zero ensemble weight until source trust has the configured minimum OOS sample count and calibration flag.
   - AI disagreement cannot block or alter a trade before source-trust validation.

5. **Legacy scoring path hardening**
   - Crypto `bot.py --mode score` now uses deployable Champion inference instead of implicit live fitting.
   - Direct fitting is research-only and is rejected outside research mode.

6. **AI runtime state isolation**
   - AI quota state is now stored under the configured runtime state directory instead of a process-working-directory relative path.

## Regression tests added

`test_round7_hardening.py` covers:

- historical Champion selection by model vintage
- rejection of legacy Champion manifests in historical replay
- AI advisory-only behavior before source calibration
- strict four-asset watchlist fail-closed behavior
- AI router state-directory determinism

## Research interpretation

Passing the test suite does **not** establish trading profitability. The hardened build enforces conservative behavior when model provenance, data coverage, profitability models, or required assets are unavailable. Production conclusions still require real historical datasets, recorded PIT news, deployable model vintages, and execution-cost validation against venue-specific order book data.
