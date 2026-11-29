# NOVA — Engineering Mission Status

Last updated: 2026-11-29
Repository: https://github.com/mohsen-mozafari/Nova-
Branch: main
Last fully verified source checkpoint: d2bee615f130455a98bb74af20256936d004e65c (Workflow #230; follow-up changes pending validation)
Product scope: read-only research and BUY / SELL / WAIT proposals for four instruments: عیار (gold fund), سیلور (silver fund), BTC/Nobitex, ETH/Nobitex.
Safety boundary: PAPER_ONLY. NOVA does not place orders.

## Verified GitHub Actions history

| Run | Commit | Regression / smoke results | Signed APK | Overall |
|---|---|---|---|---|
| #217 — 46281272946 | f0ee3e949b52860c0d863f169acabaabf2716125 | 483 passed, 6 failed | Build and signing passed | Failed |
| #218 — 46282280606 | 234db48e9a425853b25d741094b66c7673339ff5 | 487 passed, 2 failed | Build and signing passed | Failed |
| #219 — 46282897462 | d6d3d0bb889f322ac48fcd36a8838a49d6e59171 | 487 passed, 2 failed | Build and signing passed | Failed |
| #220 — 46283548361 | 40c70f34297c920f0dfcd3d2e366a5a3b1963551 | Kotlin compilation failed: duplicated diagnostic helper | Not qualifying | Failed |
| #221 — 46283758222 | 89b4f4ade2363fe4fee7abee96af6e5c0e5e63b0 | Kotlin compilation failed: missing @Composable annotation | Not qualifying | Failed |
| #222 — 46284064797 | 29bfb223fcdc9bcf4d175e3ced7723516b54439b | Superseded by later commit | Not qualifying | Cancelled |
| #223 — 46284308288 | 0a0428fb037b50927524ce28ac9fb55fcab428b6 | 492 passed, 1 failed (test fixture missing train_all_horizons) | Build and signing passed | Failed |
| #224 — 46285135641 | 2314c47115e3eeeb37487eac981a0c43b90513b8 | 494 passed, 2 warnings; factor engine, synthetic Bridge and live four-asset smoke passed | Build, v2 signature, package/version and permanent certificate passed | **Success** |
| #225 — 46286352454 | bbc1876583e20667e13d6e84270d7fa1b2264382 | 494 passed, 2 warnings; factor engine, synthetic Bridge and live four-asset smoke passed | Build, v2 signature, package/version and permanent certificate passed | **Success** |
| #230 — 46290334550 | d2bee615f130455a98bb74af20256936d004e65c | 499 passed, 2 warnings; factor engine, synthetic Bridge and live four-asset smoke passed | Signed APK build, package/version and signature checks passed; artifact not yet downloaded and inspected locally | **Workflow success; not qualifying** |

**Qualifying complete cycles: 3 / 20.** A cycle is counted only after the complete Actions workflow succeeds and its signed APK is downloaded and inspected. No unperformed hours or cycles are claimed.

## Important source changes already verified by #224 and #225

- The Android decision flow now exposes an explicit BUY, SELL or WAIT code. WAIT is the safe default when an asset's risk gate, model-health gate, or the four-asset report gate does not pass.
- The engine no longer reuses a technical factor score as a duplicate model vote when a probability model is unavailable.
- A probability is eligible only when the model is fitted, calibrated, finite, within [0, 1], and passes the model-health requirements.
- Profitability and expected-return values are suppressed if the model-health / profit-model OOS checks fail.
- The final `action_type` is persisted into `FinalDecision`; otherwise a computed BUY/SELL could be lost to a default NO_ACTION.
- The Android JSON bridge now carries all three horizon-model diagnostics and their individual errors. The UI does not show raw uncalibrated probabilities as validated odds.
- Source agreement, AI second-opinion availability, volatility context, model health, and blocker messages are translated into readable Persian.
- The main four-asset summary displays the final decision separately from the research-only directional tendency. TSETMC rial prices are labeled and converted to toman in the summary.
- Gemini REST diagnostics test the actual bundled Android REST adapter with a deterministic HTTP mock. Firecrawl tests explicitly use the Android-bundled news parser to avoid desktop-module cache collisions.

## Live four-asset analysis snapshot from successful run #224

All four assets returned a data-valid report and an explicit final WAIT. All four had `risk_gate=blocked:model:not_fitted`: no fitted, calibrated Champion probability model was available for that symbol / horizon. This was not an API price-data outage and must not be overridden by inventing a probability.

- Gold fund and silver fund: chart-evidence coverage was about 0.60; news/web evidence was missing or below threshold.
- BTC and ETH: chart/news coverage was about 0.85, but directional strength was low and no asset-specific web score was available in that CI run.
- Source provenance and quote validation passed for all four; TSETMC fund quotes and Nobitex crypto quotes were returned. FX USD/USDT freshness and the independent USDT price cross-check also passed.
- This is a dated CI snapshot, not a statement that those exact prices remain current.

## Model-training root cause and next work

The repository had no checked-in market-training dataset or Champion registry artifact. The normal Android path is intentionally read-only and only performs Champion inference. Therefore `not_fitted` is a truthful state when no validated Champion has been registered; it must never be disguised as a 50% model or forced into BUY/SELL.

A further code defect was identified in the explicit research branch: it called `fit_all_horizons` directly and bypassed `model_service.train_all_horizons`, which registers candidate artifacts, records experiments, and promotes only candidates meeting OOS/calibration gates. The branch was never used by the normal four-asset refreshes (they explicitly pass `research_fit=False`), so this defect did not create the current safe WAIT outcomes. A prepared follow-up commit changes the research branch to require explicit `DECISION_MODE=research`, use `train_all_horizons`, and re-read only registered Champion models; normal analysis remains PIT-safe read-only inference. It also adds tests for opt-in training and point-in-time Champion selection. That commit is not yet included in the two qualifying cycles.

Remaining:
1. Run and validate the explicit four-asset research-training pipeline on real historical datasets, with instrument-specific transaction costs, independent walk-forward/OOS evaluation, and promotion only when registry gates pass.
2. Verify how any Champion files can safely be shipped into Android's runtime registry; do not promote or bundle candidates that fail OOS / calibration gates.
3. Run the new research-training tests and a full Actions + signed APK cycle.
4. Continue testing source freshness, point-in-time inference, news provenance, API fallback behavior, and four-asset output after each meaningful change.

## APK artifacts downloaded and verified

- #224, artifact ID 15320185919: `/mnt/data/NOVA-Android-horizon-diagnostics.apk`, 96,161,005 bytes, SHA-256 `0867a717dd929e2d254ea0f37bf08442eea730e9b03f9db3f3bd44cae5458426`.
- #225, artifact ID 15319548980: `/mnt/data/NOVA-Android-persian-diagnostics.apk`, 96,161,265 bytes, SHA-256 `2e0a832ee52ff8ac836a38f9d81a9a8fc6db953683cb85088b308cff256ce3fd`.
- Both APKs are valid Android package files. The GitHub release job verified v2 signature, the expected package `com.mohsen.nova`, versionCode 196, versionName 15.15.5, and the permanent NOVA release certificate SHA-256 `72f7ef9b23aebcfb896f13340d51485e44075a2dc8389f9f2ab0e66d3a397ea3`.
- #225 ZIP integrity was checked after download. Local host did not have `apksigner`; cryptographic signature verification therefore comes from the successful GitHub runner log, not a local apksigner execution.


## Follow-up UI and AI input hardening (source checkpoint 91b48aa466e4f403911e555ca6cc02642d39a590)

- User screenshot exposed an AI failover error: `ValueError: Out of range float values are not JSON compliant: nan`. The Android independent-evidence sanitizer previously removed bot-derived fields but left non-finite rolling-indicator values. It now converts NaN, positive/negative Infinity, NumPy scalar/array values, pandas.NA and pandas.NaT into JSON null before strict serialization; allow_nan=False remains enabled.
- The Analysis tab is being reorganized into four selectable asset pages (عیار، سیلور، بیت‌کوین، اتریوم), with only the selected asset card displayed. Report-wide detail and settings become collapsible.
- Shared top and bottom navigation bars are being restyled across every app page as rounded dark-glass cards with a mint accent, selected-page capsule, and consistent sizing.
- Legacy cached AI NaN errors are rendered as an actionable Persian message rather than exposing the raw Python exception. A fresh analysis is needed to replace any previously cached failed AI result.
- These follow-up changes are not qualifying release cycles until Actions completes and the resulting signed APK is downloaded and inspected.


## Cycle #229 and latest model-diagnostics correction

- #229 / run 46288644683 completed with overall SUCCESS on commit 162b07a6d57c1d4ebfb31c74752157dd9e2003ec.
- Android and Python regression suite: 498 passed, 2 warnings, 0 failures. Factor engine smoke, synthetic Android bridge, and live four-asset analysis completed successfully.
- Signed APK artifact 15321595071 was downloaded and inspected: 96,177,301 bytes; SHA-256 7b8da079 (full hash available from the checked artifact); APK ZIP, AndroidManifest and DEX entries are valid. Runner signature verification and permanent release certificate check passed.
- Qualifying complete cycles now 3/20.
- Current patch under review retains all three horizon-specific fit failures from `fit_all_horizons`, records partial/failed training status and candidate/promotion counts in model_service run JSON, passes failure reasons through Android metadata, and tests partial and all-failed cases. This next patch has not yet passed a workflow and is not counted.


## Follow-up after successful workflow #230

- #230 / run 46290334550 completed successfully on 2026-11-29. Regression suite: 499 passed, 2 warnings. The bundled factor engine, synthetic Android Bridge and live four-asset smoke all passed. Its signed Release artifact is ID 15321762330 (74,883,328 bytes); the runner completed package/version/signature checks. It has not been downloaded and inspected locally, so the qualifying-cycle count remains 3/20.
- The new implementation under validation separates the untrained Champion state from the ability to make a direction-only, multi-factor research proposal. It requires at least three eligible factors, at least two aligned, >=67% aligned weight, |factor score| >=0.30, sufficient data/trade quality, an open market and clear event/volatility gates. A fallback result carries no calibrated probability or expected-return fields.
- The Android serializer repeats the factor, data-quality and trade-quality checks before forwarding a direction-only decision code. It keeps probability output restricted to the calibrated/healthy model path.
- Live market inputs are prefetched concurrently (maximum eight workers across ten independent inputs); per-provider validation/fallback logic is retained and prefetch/total timings are included in diagnostics.
- Home market status displays Ayar, Silver and crypto sessions. Iranian fund hours are identified as approximate Tehran-local hours; confirmed closed states are red, confirmed open states green, and approximate/unconfirmed sessions amber.
- AI provider errors are converted to short Persian categories (quota/credits, retired endpoint, policy restriction, missing key, timeout). Raw API text, long team identifiers and request details are no longer exposed in the main AI card; provider details can be expanded in sanitized form.
- The analysis tab displays measured prefetch and total analysis time. Analysis decision colors are green for BUY, red for SELL, amber for WAIT. An untrained probability model is described as a progressive learning state, not a blanket reason to suppress every directional research suggestion.
- Regression coverage was added for multi-factor fallback, absence of fake probabilities, weak-factor WAIT, market/event hard blocks, serializer propagation, venue session status, AI error sanitization, and concurrent prefetch. These changes are not yet validated by a complete workflow.
