# NOVA autonomous engineering mission

Updated: 2026-11-29 (Asia/Baku)

## Current checkpoint — 2026-11-29

- Mission state: active. No background work or unperformed hours are claimed.
- Code bundle commit: `5c2abe62622b45b7087e36e0ab09af46ed5ab556`.
- Regression-hardening commit: `164f21e84f5ef57858f3c2e5b1747a1d69740df0`.
- APK target in this bundle: versionName `15.14.2`, versionCode `183`.
- Qualified engineering cycles: 4 of 20. This new update does not count as a completed cycle until its tests, signed Release build, package/signature checks, Artifact download, and applicable live diagnostics succeed.
- Failed build attempts added since the previous checkpoint: Bootstrap #199 and #200. Historical failed attempts #130, #131, #132, #135, #136 remain counted; total known failed attempts: 7.
- Latest previous signed Release APK: Bootstrap #198, run `46218011286`, source commit `7de3e4cf39adcd3b5246b02db81eae0b9de9fb4e`, artifact `15292399065` (`NOVA-Android-signed-release`, 74,809,409 bytes compressed). GitHub log confirms package `com.mohsen.nova`, versionCode `181`, versionName `15.14.0`; APK signer SHA-256 `72f7ef9b23aebcfb896f13340d51485e44075a2dc8389f9f2ab0e66d3a397ea3`, matching the permanent keystore. This APK predates the present fixes and is not version 15.14.2.
- Bootstrap #199 (run `46240048263`) failed after 438 tests passed and one failed: the desktop/root `unified_signal_provider.py` still joined microsecond and nanosecond timestamp keys. The Android and root copies plus a regression test were fixed in commit `5b4103da9d8438165982fafed53435ab4c528b87`.
- Bootstrap #200 (run `46240411614`) passed 440 regression tests and the bundled Android factor smoke test, then failed the Android bridge smoke at the four-asset assertion. The smoke step ran from the repository root with only `PYTHONPATH=android/app/src/main/python`; Python gives the working directory precedence over PYTHONPATH, so the Android bridge could import same-named desktop `nova_services`, `watchlist_analysis`, `multi_factor` and `data_fetcher` modules. The live diagnostic already used an explicit Android path and passed. The smoke step now runs in the Android Python directory and asserts that every loaded module resolves inside the bundled APK source directory; failure output also includes the complete asset diagnostics.
- Live diagnostic #36 (run `46240048261`) passed on four real assets with complete watchlist validation. It showed different chart results: عیار +0.1251, سیلور −0.0729, BTC −0.0149 and ETH −0.0713. These were research scores, not approved trade entries.
- Changes in the current code bundle:
  1. Fix Android bridge CI import precedence and expose actionable diagnostics if any required asset is missing.
  2. Use a shared fund-analysis call so both عیار and سیلور receive the independent free-market USD history.
  3. Attribute gold/silver evidence factors to their actual providers (TSETMC, Yahoo/DXY, NerkhAra/Bitpin, TGJU) instead of defaulting all factors to TSETMC.
  4. Make the risk-gated final decision the sole primary decision card; label raw research stance as non-executable, and avoid contradictory title/detail messages.
  5. Display BTC/ETH local toman quotes and USDT candle prices separately; preserve FX as valuation context only.
  6. Bound the analysis page scroll viewport and compact header/navigation to reduce overlap on phone screens.
  7. Add regression tests for source attribution, silver USD context, UI decision ordering, and Android module resolution.
- Current CI state for version 15.14.2: pending the push of this checkpoint and the resulting Actions run. No version 15.14.2 APK is claimed until the artifact is retrieved and its signature is verified.

## Remaining work

1. Verify the new workflow end-to-end, especially Android bridge synthetic smoke, Android factor smoke, Gradle Release assembly, package/version validation, and signature match.
2. Download and inspect the new signed Release APK; verify artifact ZIP integrity and APK package, version, signer digest, ABI set, and file SHA-256.
3. Re-run live four-asset diagnostic after the bundle commit and validate data source, quote units, timestamps, freshness, fallback flags and all four per-asset outputs.
4. Audit TSETMC quote freshness/market-closed handling and zero/missing volume, trade count, day range, and NAV fields; do not treat a closing-price timestamp as proof that an active market is trading.
5. Add and validate an independent, time-stamped live USD-free-market confirmation source. Keep the quote flagged as single-source when a second current source is unavailable.
6. Audit cross-market timestamp alignment and stale-source tolerances across all Android and desktop data paths; forbid future joins.
7. Validate per-asset news relevance, publisher quality, publication time, duplicates, and source attribution.
8. Assess calibrated champion-model coverage for each asset and horizon using out-of-sample evidence only; do not weaken fail-closed risk gates just to produce BUY/SELL labels.
9. Verify external AI evidence sanitization and independent second-opinion schemas across all provider routes.
10. Verify demo/synthetic data cannot enter live analysis paths and that all live outputs remain read-only/paper-only.
11. Continue distinct engineering cycles toward 20. A cycle counts only after a meaningful code change, relevant tests, successful signed Release build, package/signature verification, and downloadable Artifact. Live validation is required where the changed logic affects live data.


## Cycle 1 — partial-evidence research and point-in-time news diagnostics

Commit: `c4949ae5f41f12989c5afdd93e8e678f4717824e`.

- Preserved chart-led directional research when optional news/web context is missing, with explicit partial-context labels.
- Separated directional strength from evidence strength/confidence; 75% is a full-context target, not a hard directional gate.
- News scorer now reports supplied/deduplicated/relevant article counts and future-filtered articles.
- Bootstrap #128 (`46194648571`) passed: 413 tests, 2 warnings; Android factor/bridge smoke tests, Gradle and APK signature/package verification all passed.
- Live #18 (`46194648632`) passed against four real assets without synthetic data.
- Artifact `15283576270`, `NOVA-Android-debug-APK`, ZIP 78,110,543 bytes. APK `com.mohsen.nova.debug`, versionCode 175, versionName `15.12.0-debug`, size 99,404,745 bytes, SHA-256 `9c2b94507ca64992e5df3fb21905b528540b38a50084c90836cce9d23bda1fcd`; v2 signature valid; arm64-v8a and x86_64.
- Debug signing certificate differs from the previous debug artifact; uninstall/reinstall required.
- Live: BTC/ETH trade timestamps were fresh and verified; gold/silver timestamps were verified but stale/market-closed. No asset had a calibrated champion probability model; trade gate correctly blocked execution. Optional USDT/IRT history returned Nobitex HTTP 403.

## Cycle 2 — preserve provider provenance through Android serialization/UI

Commit: `e056709921cdf3cffdff60555e81de1e9fca7df1`.

- Preserved `data_source` and `data_sources` metadata in the Android JSON serializer.
- Rendered asset history/provider/fallback lineage in the expandable evidence section.
- Added a serializer regression test and made the live diagnostic fail if any asset lacks provenance.
- Bootstrap #129 (`46195286347`) passed: 414 tests, 2 warnings; Python compile, factor smoke, bridge smoke and Gradle succeeded.
- Live #19 (`46195286316`) passed with `provenance_validation.ok=true` and no missing assets.
- Artifact `15283491829`, ZIP 78,109,451 bytes. APK versionCode 175, versionName `15.12.0-debug`, size 99,403,537 bytes, SHA-256 `50606e20e49b842a59e722400eb544497a53618539c9728956fe35ff7092eb8a`; v2 signature valid; arm64-v8a and x86_64.
- Debug certificate changes per runner; uninstall/reinstall is required. Stable release signing still needs a persistent protected keystore.
- Optional USDT/IRT macro history returned HTTP 403; calibrated probability model coverage is still unavailable for the live four-asset diagnostic.

## Cycle 3 — timestamp-aware BTC/ETH quote fallback and distinct APK version

Engineering commit: `8b4b63a0416ad1a6bcc67369b4a26f2a835010f5`.

- If Nobitex spot stats returns a price but its trade timestamp is missing, invalid, future-skewed or more than 24 hours old, the Android engine tries a public Binance ticker.
- Binance is accepted only with positive price and a valid timestamp not more than 5 minutes in the future or 24 hours old.
- If Binance is absent/stale, the available Nobitex RLS-to-Toman quote is preserved but marked non-live, with the reason recorded. Currency units remain explicit.
- Added three regression tests for missing timestamp + fresh Binance fallback, stale Binance rejection, and stale Nobitex + fresh Binance.
- Bumped Android versionCode to 176 and versionName to 15.12.1.
- Bootstrap #130 (`46196022835`) — tests and Gradle APK assembly passed, but the verification step's hard-coded expectation for versionCode 175 / 15.12.0-debug caused the workflow to fail and skip artifact upload.
- Live #20 (`46196022828`) succeeded with four real assets and provenance validation `ok=true`. BTC/ETH happened to have fresh Nobitex trade times, so live fallback was not exercised by this run; fallback behavior is covered by mocked regression tests.
- Bootstrap #131 is checking the first sed-based parser. The AWK parser is in #132, but its variable interpolation required one further shell correction. This commit now uses simple shell variable concatenation; the next run validates it.
- Before the mission can count this cycle, the corrected bootstrap must pass, upload an APK and the APK must be downloaded and verified.
- Bootstrap #131 (`46196611323`) / #132 (`46196739389`) / #133 (`46196799594`) are concurrent retries of the APK-version check. #130 failure is confirmed. Cycle 3 does not count until a corrected workflow uploads and verifies APK v176.
- Binance timestamp source audit found a second defect: `/api/v3/ticker/24hr.closeTime` is not the event timestamp of an individual last trade. A separate follow-up cycle replaces this with actual `/api/v3/trades.time` and a contract regression test.

## Cycle 4 — use actual Binance trade event time

Source commit pending; validation pending:
- Replaced /api/v3/ticker/24hr.closeTime with GET /api/v3/trades time field for the fallback quote timestamp.
- Uses Binance public market-data host for Binance and Binance.US host for Binance.US.
- Validates non-empty recent trade rows, positive trade price and positive millisecond event timestamp; chooses the greatest event time defensively.
- Added contract tests for endpoint, params, unsorted rows, actual time and rejection of rows that only carry closeTime.
- Bumped versionCode to 177 and versionName to 15.12.2.
- Bootstrap #134 (`46196988549`) and live #21 (`46196988570`) are the corresponding validations; pending at last status checkpoint.

## Cycle 5 — enforce AI evidence independence at every router boundary

Engineering commits:
- Android router implementation: `94e454873cd527a2b2b87be5584de0d69e914127` (the Android copy already called the shared sanitizer).
- Desktop parity fix: `57e32cdcf26cce006f2a389b35c8a24d58f9636e`.
- CI path-filter coverage: `ed5695ba07a4e6ffac2abd9bb9e595f2c12c7c38`.

Findings and changes:
- #135 and #136 failed at the same two regression tests because root-level `ai_router.py` did not sanitize evidence, although the Android copy did. The external Gemini/provider boundary in the desktop router could therefore receive NOVA-derived probabilities and decision fields.
- Root desktop router now reuses `ai_second_opinion._sanitize_external_evidence`, sanitizes before prompt construction, and passes the same cleaned evidence object to every provider, including Gemini.
- CI path filters now include `ai_router.py`, `ai_second_opinion.py`, and `test_ai_provider_chain.py`, preventing this class of desktop-only regression from escaping the Android bootstrap test workflow.
- Existing tests cover nested probability, bot score, recommendation, risk gate, decision_result and derived_evidence removal while preserving raw prices, volume, market regime and news.
- Bootstrap #137 result: pending verification; do not count cycle 5 until tests, Android build, package/signature checks and artifact download all pass.

## Remaining engineering work

1. Audit all four assets for data freshness, unit correctness, stale/future timestamp handling and point-in-time alignment.
2. Verify Binance fallback event-time semantics. Binance `GET /api/v3/trades` returns each recent trade with its actual `time`; the existing ticker `closeTime` field is not a per-trade timestamp. Replace the current event timestamp implementation and add a contract test before claiming Binance fallback is fully validated.
3. Add a vetted optional USDT/IRT history source; keep HTTP 403 diagnostics and do not substitute low-quality estimates without explicit quality labels.
4. Audit provider outage handling and cross-market feature completeness.
5. Validate news source credibility, recency, duplication and per-asset relevance.
6. Audit technical indicators, multi-horizon agreement and cross-asset context.
7. Improve champion model coverage and out-of-sample calibration per asset without fitting on live request data or weakening the trade gate.
8. Harden AI evidence sanitization and schema/source validation across every provider route.
9. Verify synthetic/demo data cannot enter a live decision path.
10. Review compact four-asset source-attributed evidence cards and UI ordering.
11. Continue distinct, test/build/review cycles. A cycle needs relevant passing tests, successful APK package/signature checks, a downloadable artifact and live checks where applicable.

## Accounting rules

A cycle counts only when a distinct meaningful code change is committed, relevant tests pass, an Android APK is built and package/signature checks pass, and a downloadable Artifact exists. Re-runs without a new engineering change do not count as new cycles. Failed attempts are tracked separately. No work hours are inferred from elapsed wall time.
