# NOVA autonomous engineering mission

Updated: 2026-11-29 (Asia/Baku)

## Current checkpoint — verified after Cycle 11; Cycle 12 committed, validation pending

- Mission state: active; target remains 20 qualified engineering cycles. Work hours are not measured and are not claimed.
- Branch: `main`.
- Latest verified engineering commit before Cycle 12: `895bc69c8be5fe0b9be2fc60403c2d1cdcb4eda6`; Cycle 12 UI changes are being committed.
- Latest verified Android Release: `15.14.8`, versionCode `189`.
- Qualified engineering cycles: **11 of 20**. Each counted cycle requires a distinct engineering change, relevant tests, a signed Release APK, package/version/signature checks, a downloadable Artifact and live validation when the change affects live providers.
- Cycle 9: Bootstrap #205 run `46250463722` and Live #40 run `46250463719`, both successful. Release `15.14.6`, versionCode `187`, Artifact ID `15305513769`.
- Cycle 10 commit `8068dfae8feb159892361a5f1bcdf0790d30786f`: per-provider OHLCV quality components, source-quality summary, explicit 0.70 gate details, service serialization and live validation. Bootstrap #206 `46252978467` and Live #41 `46252978497` both succeeded; **458 tests passed, 2 warnings**. Release `15.14.7` code `188`; Artifact ID `15307275902`; ZIP SHA-256 `da5e03a684ab92f6797ed768b4534d640f015ce716cdd5fbecc0a7c3eb7d48ab`; APK SHA-256 `509dda0999bbfbcdc6c555f2241307837ae3ee32a7625d4031561aca8363993e`.
- Cycle 11 commit `895bc69c8be5fe0b9be2fc60403c2d1cdcb4eda6`: AYAR/SILVER cutoff now uses fresh verified TSETMC last-trade time, with safe historical fallbacks and five deterministic tests. Bootstrap #207 `46253815078` and Live #42 `46253815072` both succeeded; **463 tests passed, 2 warnings in 142.42s**; Factor Smoke and Android Bridge Smoke passed; Gradle build and signature verification passed. Release `15.14.8`, versionCode `189`, package `com.mohsen.nova`; Artifact ID `15307232436`; ZIP size 74,813,418 bytes; ZIP SHA-256 `35d6a41f52d3d0e0f2e871da0f68168d21c96aeadf95ede1e4c1a0fb4757ab43`; extracted APK size 96,094,461 bytes; APK SHA-256 `6868945568d4781b410a66859809c21b5d2dbec95da94041836c597fb55e6a6f`. APK archive integrity passed, classes.dex/classes2.dex and arm64-v8a/x86_64 libraries confirmed. CI verified APK v2 signer certificate SHA-256 `72f7ef9b23aebcfb896f13340d51485e44075a2dc8389f9f2ab0e66d3a397ea3`, matching permanent NOVA Release keystore.
- Cycle 11 live finding: AYAR and SILVER cutoffs came from verified TSETMC trade quotes (`2026-11-29T10:48:36Z` and `10:47:52Z`). Source-quality averages `0.855` and `0.855` cleared the unchanged `0.70` threshold; no low-quality, future-dated or empty sources. BTC and ETH quality gates passed at approximately `0.88`; their internal research outputs remained WAIT and their calibrated champion model remains unavailable. Metal internal research signals remain partial/low-strength. Do not present these as executable trade recommendations.
- Four-asset identity/provenance, source-quality diagnostics, fund cutoff validation, and fresh Toman USD/USDT quote checks all passed on Live #42.
- Cycle 12 changes: Android evidence UI displays time basis, aggregate gate and blockers, source-quality summary, worst-first per-source quality, OHLCV component scores, row counts, timestamps and status labels. No decision/risk calculation is changed. Planned Release `15.14.9`, versionCode `190`; validation pending.
- Historical failed Bootstrap attempts remain **7**: #130, #131, #132, #135, #136, #199, #200. Cancellation at #202 attempt 1 is tracked separately, not counted as a code failure.
- Work hours: not measured; the requested 20-hour target is not claimed as completed.


## Cycle 8 — reject future timestamps in market and source-quality data

Engineering commit: `2d24e5648eb29789c4d4ed5b2f15835763537725`.

- Mirrored the market-quality implementation in root/Desktop and Android `market_quality.py`.
- Added `FUTURE_TIMESTAMP_TOLERANCE_SECONDS=60`; OHLCV whose maximum timestamp exceeds decision `as_of` by more than 60 seconds now returns zero freshness, timestamp quality and score with `timestamp_status=future_dated`.
- Small positive clock skew within 60 seconds is separately labelled `within_clock_skew_tolerance`; ordinary timestamps are labelled `valid`.
- Source-quality attachment in Android and Desktop now chooses the maximum valid source timestamp rather than trusting the last DataFrame row; future date-only and OHLCV sources receive zero quality, explicit `future_timestamp_after_reference`, no age-as-zero claim, and freshness score zero.
- Added six parametrized Android/Desktop regression cases: future OHLCV in point-in-time replay; permitted 30-second clock skew; and future date-only source metadata including deliberately unsorted rows.
- Bumped Android versionCode to 186 and versionName to 15.14.5.
- Bootstrap #204 and Live #39 passed. Live validation found no false-positive rejection of the current actual provider timestamps; all four instruments, provenance, FX quote checks and both fresh USD/USDT quotes were valid.

## Cycle 7 — exact four-asset identity parity for Desktop

Engineering commit: `0dce4b123f0f3779f7206d1b53e02ea61bb9bee9`.

- Ported Android's exact canonical identity validator to root/Desktop `watchlist_analysis.py`.
- Requires exactly one AYAR, SILVER, BTC, and ETH report; rejects duplicate rows, missing assets, unknown symbols, null reports and substring lookalikes such as `XBTC/USDT`.
- Wired validation into the Desktop full-decision evidence gate, so a four-row input with BTC repeated instead of ETH cannot be decision-ready.
- Added tests that load the actual root module and prove valid/duplicate/lookalike handling and Paper-gate rejection.
- Bumped versionCode to 185 and versionName to 15.14.4.
- Bootstrap #203 (`46248319626`) passed 448 tests, Factor Smoke, Android Bridge Smoke, Gradle Release, package/version check, permanent signature match and Artifact upload.
- Artifact ID `15304443743`; downloaded ZIP and APK inspected. No distinct live Desktop provider-analysis run was made for the root-only validation change; direct unit/integration tests cover the actual Desktop module.

## Cycle 6 — exact four-asset identity and uniqueness for Android

Engineering commit: `78f088236de3caf63900d39a1b58fe193525e79e`.

- Replaced substring-based watchlist validation in Android with exact canonical asset mapping.
- Added missing, duplicate, unknown-symbol and null-report diagnostics; the four required instruments must each occur exactly once.
- Connected strict validation into the full-decision evidence gate.
- Added regression tests proving duplicate BTC cannot stand in for ETH and `XBTC/USDT` is not BTC.
- Bumped versionCode to 184 and versionName to 15.14.3.
- Bootstrap #202 attempt 2 (`46247043240`) and Live #38 (`46247043273`) passed. Bootstrap tests: 446 passed, 2 warnings; signed APK, permanent signer and Artifact were verified.
- Artifact ID `15304182981`. Attempt 1 of #202 was cancelled after 446 tests and both Android smoke tests passed, but before SDK/Gradle/build; it does not count as a successful APK cycle.

## Remaining engineering work — next sequence

1. Audit TSETMC current quote time handling: its latest quote adapter still has its own five-minute future tolerance and may clamp a future quote age to zero. Align it with the shared 60-second tolerance, add explicit invalid/future quote status and tests, and verify daily close vs actual latest trade are not conflated.
2. Investigate the AYAR/SILVER `data_quality` risk blocks from Live #39. Determine whether low score is stale fund history, daily candle age, or another provider component. Improve diagnostics and legitimate session-aware quality scoring only; do not simply lower the risk threshold.
3. Audit TSETMC market session, actual last-trade timestamp, zero/missing volume, day range, trade count and NAV. A close-price timestamp is not proof of an active trade.
4. Verify USD-free-market independent confirmation. Keep single-source and stale status explicit when a second fresh provider is unavailable.
5. Continue cross-market timestamp, stale-source, unit-alignment and point-in-time join audits across Android/Desktop; future joins must remain impossible.
6. Validate news recency, per-asset relevance, publisher reliability, duplicates and source attribution; diagnose optional news/web evidence gaps.
7. Build calibrated champion-model coverage per asset and horizon using out-of-sample evidence only. Retain fail-closed gates while calibration is absent.
8. Continue AI evidence sanitization and independent second-opinion schema validation across every provider route.
9. Verify synthetic/demo data cannot leak into live analysis and all outputs remain read-only/paper-only.
10. Continue cycles 9–20. Every counted cycle needs a meaningful independent code change, relevant passing tests, signed Release APK, package/signature check, downloadable Artifact and live validation where applicable.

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
