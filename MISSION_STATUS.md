# NOVA autonomous engineering mission

Updated: 2026-11-29 (Asia/Baku)

## Current checkpoint — verified after Cycle 7

- Mission state: active. No background work or unperformed hours are claimed.
- Branch: `main`.
- Latest engineering commit: `0dce4b123f0f3779f7206d1b53e02ea61bb9bee9` — Desktop/root exact four-asset identity validation, Paper decision-gate integration, regression tests, and Android Release version bump.
- Current Android Release: versionName `15.14.4`, versionCode `185`.
- Qualified engineering cycles: **7 of 20**. A cycle requires a distinct meaningful change, relevant passing tests, successful signed Release build, package/signature verification, and downloadable Artifact. Live validation is required where the changed behaviour is directly live-data dependent.
- Recent successful runs: Bootstrap #201 (`46245467037`), Live #37 (`46245467030`), Bootstrap #202 attempt 2 (`46247043240`), Live #38 (`46247043273`), and Bootstrap #203 (`46248319626`). #202 attempt 1 was cancelled after 446 tests and both Android smoke tests succeeded but before Android SDK/Gradle; it is counted as a cancellation, not a failed code attempt.
- Known failed build attempts remain **7**: #130, #131, #132, #135, #136, #199, #200. The #202 first attempt is separately recorded as one cancellation.
- Latest signed Release Artifact: ID `15304443743`, name `NOVA-Android-signed-release`, Build #203. Compressed ZIP size 74,811,806 bytes; SHA-256 `c6fae728b013423c5563b37c95396990eaf64a6b364b7e9e3ed003400492acc7`.
- Downloaded APK: `app-release.apk`, 96,094,285 bytes; SHA-256 `ff9a23aa459a839226e9be369e9b9530947de7e4789eabf063bae17d90737884`. Artifact ZIP and APK ZIP integrity passed; AndroidManifest, DEX files, resources, and ABIs `arm64-v8a` and `x86_64` were inspected.
- CI verified package `com.mohsen.nova`, versionCode `185`, versionName `15.14.4`, signer certificate SHA-256 `72f7ef9b23aebcfb896f13340d51485e44075a2dc8389f9f2ab0e66d3a397ea3`, matching the permanent Release keystore.
- Bootstrap #203 passed **448 tests, 2 warnings**; Android factor smoke and Android bridge synthetic smoke passed. Gradle reported `BUILD SUCCESSFUL in 1m 6s`; package/signature validation and Artifact upload passed.
- Live #38 remains the most recent real-data diagnostic (commit before Desktop-only parity commit): all four assets present, provenance valid, no market/macro/fallback errors. It is an Android-path live diagnostic and is not represented as a separate live Desktop run.
- The decision gate remains fail-closed: research labels in Live #38 differed (AYAR BUY; silver, BTC and ETH WAIT), but all four final decisions were blocked by `model:not_fitted`. No calibrated champion probability model is currently approved for these four instruments. Do not weaken this gate or present research labels as executable orders.
- Work hours: not measured; no claim of 20 hours is made.

## Cycle 7 — exact four-asset identity parity for Desktop

Engineering commit: `0dce4b123f0f3779f7206d1b53e02ea61bb9bee9`.

- Ported Android's exact canonical identity validator to root/Desktop `watchlist_analysis.py`.
- The validator now requires exactly one AYAR, SILVER, BTC, and ETH report; it rejects duplicate rows, missing assets, unknown symbols, null reports, and lookalikes such as `XBTC/USDT`.
- Wired this validation into the Desktop full-decision evidence gate; a four-row list with BTC repeated in place of ETH is not decision-ready.
- Added root/Desktop regression tests that load the actual root module, exercise valid/duplicate/lookalike symbol sets, and prove the Paper gate rejects a duplicated fourth asset.
- Bumped Release versionCode to 185 and versionName to 15.14.4.
- Bootstrap #203 (`46248319626`) passed 448 tests, Android Factor Smoke, Android Bridge Smoke, Gradle Release, package/version check and permanent keystore signature verification. Artifact ID `15304443743` was downloaded and inspected.
- Live #38 continues to confirm the Android path, but no distinct live Desktop provider-analysis run was launched for this Desktop-only change; the added Desktop logic is covered by direct unit/integration regression tests.

## Remaining work — next engineering sequence

1. Fix future-dated OHLCV/source timestamps in both copies of `market_quality.py` and both `_attach_source_quality` paths. Future data relative to the decision's `as_of` must not be clamped to age zero or scored as fresh.
2. Add tests for unsorted history, latest timestamp selection, future timestamps, allowed clock skew, historical replay, and explicit source-quality diagnostics.
3. Audit TSETMC freshness and session status, last-trade timestamp, zero/missing volume, day range, trade count, and NAV; do not infer active trading from a closing-price timestamp.
4. Verify independent USD-free-market confirmation and keep single-source status explicit when a fresh second provider is unavailable.
5. Continue cross-market timestamp, stale-source, and unit-alignment audits across Android and Desktop; reject future joins.
6. Validate news recency, per-asset relevance, publisher reliability, duplicates, and source attribution.
7. Build/validate calibrated champion-model coverage per asset and horizon using out-of-sample evidence only; retain fail-closed decision gates while coverage is absent.
8. Continue AI evidence sanitization and independent second-opinion schema checks across every provider route.
9. Verify synthetic/demo data cannot leak into live analysis and that all outputs remain read-only/paper-only.
10. Continue distinct engineering cycles toward 20. Every counted cycle needs an engineering change, relevant tests, signed Release build, package/signature verification, downloadable Artifact, and live validation where the changed logic affects live data.

## Accounting rules

A cycle counts only when a distinct meaningful code change is committed, relevant tests pass, an Android APK is built and package/signature checks pass, and a downloadable Artifact exists. Live validation is required where applicable. Re-runs without a new engineering change do not count as new cycles. Failed attempts and cancellations are tracked separately. No elapsed time is translated into claimed work hours.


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
- Validation checkpoint: the consolidated implementation is covered by Bootstrap #201 (`46245467037`) and Live #37 (`46245467030`), both successful on the integrated source bundle. Cycle 6 then hardened Android four-asset identity validation; Cycle 7 added the same protection to Desktop.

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
