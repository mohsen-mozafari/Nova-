# NOVA — Engineering Mission Status

Last updated: 2026-11-30
Repository: https://github.com/mohsen-mozafari/Nova-
Branch: main
Last fully verified source checkpoint: 96e1adb2e6a0ac33eba67cc23c22038bb833aa9e (NOVA Android v15.15.7; validation run 46317107516 and signed public release run 46318034948 passed)
Latest public Android release: v15.15.7 · versionCode 198 · versionName 15.15.7
Product scope: read-only research and BUY / SELL / WAIT proposals for four instruments: عیار (gold fund), سیلور (silver fund), BTC/Nobitex, ETH/Nobitex.
Safety boundary: PAPER_ONLY. NOVA does not place orders.


## Final verified Android release 15.15.7 — 2026-11-30

- Pull request #12 was merged into main at `96e1adb2e6a0ac33eba67cc23c22038bb833aa9e`.
- Validation workflow #34 / run `46317107516` completed successfully on source commit `6c66e93939b1d38cd447883e77b37492c3b7fc03`: **526 passed, 2 warnings, 0 failed**; bundled Android Python compile, read-only four-asset smoke, learning journal validation and RSS news validation all passed.
- Signed release workflow run `46318034948` completed successfully on the merged commit. It restored the protected permanent NOVA keystore, built the Release APK, verified package/version metadata, verified the APK certificate against the permanent keystore, uploaded the artifact, and published the public GitHub Release:
  - Release: https://github.com/mohsen-mozafari/Nova-/releases/tag/v15.15.7
  - Asset: `app-release.apk`, 96,226,253 bytes
  - SHA-256: `d736bab990b7188adaea08315d4cee8e0a582aa194604cfcd4ee970396b145da`
  - Android package: `com.mohsen.nova`; versionCode 198; versionName 15.15.7.
- The release artifact was downloaded, its ZIP integrity checked, and its extracted APK SHA-256 matched the public GitHub Release asset digest exactly.
- The updater now reads the stable GitHub Releases list, compares semantic versions, and offers only a newer APK. The real public `v15.15.7` Release is present, so the endpoint it checks is no longer an unpublished-artifact/404 path.
- News page auto-load now retries after the app-wide busy state clears, avoids duplicate requests for the same asset, and requests RSS without waiting for optional Firecrawl. The final live smoke returned 40 RSS articles from 5 Iranian and 8 international publishers. Tehran Business News was reachable but had no related result in that sample; this is reported as `empty`, not a connection failure. Firecrawl was explicitly deferred for the RSS-only cycle.
- Learning now records eligible raw per-asset observations even when the report-wide trade gate blocks BUY/SELL, deduplicates repeated market snapshots, and safely backfills only archived live observations that still contain raw features. The smoke recorded 4 of 4 eligible assets. There were 4 observations, 0 resolved outcomes and 4 unresolved outcomes; the learner correctly returned `insufficient_data` because each exact symbol/horizon/regime context still needs 120 resolved outcomes plus independent validation. No target or outcome was fabricated, and no Champion was promoted.
- The live decision matrix returned WAIT for all four instruments in that run. Each used `blocked:directional_evidence_insufficient` with `not_fitted`; factor scores were close to neutral and directional support was 0%. This is a conservative, evidence-backed WAIT—not a random shared decision. The model probability path remains unavailable until a real Champion passes calibration/OOS checks; thresholds were not lowered to manufacture BUY/SELL.
- External AI provider testing now exercises the actual Gemini → xAI → Cloudflare → OpenRouter failover chain. The default Cloudflare model was changed from the retired Llama 3.1 model to the active `@cf/meta/llama-3.3-70b-instruct-fp8-fast`; custom `CLOUDFLARE_MODEL` remains supported. Actual user API keys and provider quotas still need to be tested on the installed Release using the in-app connection check.
- Debug and Release detect their actual package build type. Their Android app IDs and encrypted secret stores remain separate; users switching from Debug to Release must re-enter the provider keys in Release.

**Qualifying complete cycles: 5 / 20.** The 15.15.7 cycle includes completed CI, 526 passing tests, live four-asset/news/learning smoke, signed Release build, permanent-certificate verification, public release publication, and a downloaded APK whose SHA-256 matches the published asset.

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
| #230 — 46290334550 | d2bee615f130455a98bb74af20256936d004e65c | 499 passed, 2 warnings; factor engine, synthetic Bridge and live four-asset smoke passed | Signed APK build, package/version and signature checks passed; artifact not locally inspected | **Workflow success; not qualifying** |
| #231 — 46294348896 | 296c0440f3aced1508ed1203e7db6e40e91b86b2 | 505 passed, 2 warnings; factor engine, synthetic Bridge, live four-asset analysis, provenance, source-quality and fund-cutoff validations passed | Signed APK build, package/version and permanent signing-certificate checks passed; artifact downloaded and APK ZIP integrity verified locally | **Success** |

**Qualifying complete cycles: 4 / 20.** A cycle is counted only after the complete Actions workflow succeeds and its signed APK is downloaded and inspected. No unperformed hours or cycles are claimed.

## Important source changes already verified by #224–#231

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


## Verified follow-up in successful workflow #231

- #231 / run 46294348896 completed successfully on 2026-11-29 for source commit 296c0440f3aced1508ed1203e7db6e40e91b86b2. Regression suite: **505 passed, 2 warnings, 0 failures** in 179.45 seconds. Bundled factor-engine smoke, synthetic Android Bridge smoke, and live APK-equivalent four-asset analysis all passed.
- Live analysis returned a complete watchlist with exact required identities: عیار 85.98% data quality, سیلور 86.0%, BTC 88.0%, ETH 88.0%. Market errors, macro errors and provider fallbacks were empty. Fresh USD/USDT-to-toman quote checks passed. Provenance, per-source-quality diagnostics and verified fund analysis cutoffs all passed.
- All four *internal research stance* recommendations were WAIT in this live snapshot because the directional scores were weak: عیار +0.1163, سیلور +0.0013, BTC +0.0916, ETH +0.0744. The fallback correctly does not force a BUY/SELL when evidence is below its direction-strength threshold. No calibrated Champion probability model was available, so no probability or expected-return value was fabricated.
- Concurrent market prefetch completed in **41.88 seconds**, with 0 prefetch input failures. Full live four-asset analysis completed in **96.75 seconds**. The previous #229 serial live smoke took about 4m08s (~248 seconds); this run was about 61% shorter. These are single-run CI measurements, not a guaranteed duration on every device/network.
- The untrained Champion state is now separated from direction-only research proposals. The direction-only fallback requires at least three eligible factors, at least two aligned, >=67% aligned weight, |factor score| >=0.30, sufficient data/trade quality, an open market and clear event/volatility gates. Fallback results contain no calibrated probability or expected-return fields.
- The Android serializer repeats the eligibility checks before forwarding a direction-only decision code. Calibrated probability output remains restricted to the healthy calibrated model path.
- Live market inputs are prefetched concurrently (maximum eight workers across ten independent inputs) while retaining provider validation and fallback rules. Prefetch and total analysis timings are exposed in report diagnostics and the Android UI.
- Home market status shows Ayar, Silver and crypto venue sessions. Iranian fund hours are explicitly approximate Tehran-local estimates; confirmed closed states are red, confirmed open states are green, and approximate/unconfirmed states amber.
- AI provider errors are translated into short Persian categories (quota/credits, retired endpoint, policy restriction, missing key, timeout). Raw HTTP text, account/team identifiers and request details are hidden; provider details are expandable and sanitized.
- Decision colors are green BUY, red SELL and amber WAIT across the analysis tabs, decision cards and asset cards. An untrained model is described as a progressive learning state, not a reason to suppress all research.
- Regression coverage includes direction-only fallback, no fake probabilities, insufficient-factor WAIT, market/event hard blocks, serializer propagation, venue session state, AI error sanitization, and concurrent prefetch.

## Signed artifact #231 — locally inspected

- GitHub artifact ID 15322519601; archive size 74,902,238 bytes. Extracted APK: 96,193,309 bytes; local SHA-256 `2528ba1a875fc1a1e8343c8b59254ae91ef5e3fa5b813777797a3d0ea186e50a`.
- APK package `com.mohsen.nova`, versionCode 196, versionName 15.15.5. GitHub Release runner verified the APK signature against the permanent NOVA certificate and checked package/version. Local ZIP integrity test passed. The local environment did not have apksigner, so cryptographic signature verification is attributed to the successful GitHub runner log.
- Qualifying complete cycles: **4 / 20**.
