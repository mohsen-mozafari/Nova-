# NOVA autonomous engineering mission

## Active checkpoint — December 6, 2026

- **Qualified engineering cycles: 20/20.** The 20-cycle release/build target has now been met through distinct engineering commits, regression tests, Android smoke tests, live four-asset validation, signed Release verification and downloadable APK artifacts. This does not mean 20 working hours were completed; work hours are not measured or claimed.
- **Cycle 20 commit:** \`dca733d8d81a71eb8700cc8e23de0875d70602c2\` — \`NOVA 15.16.4: normalize learning progress and fix release regression\`.
- **Workflow #242:** run \`47637866192\`, overall conclusion \`success\`. Both GitHub Actions jobs completed successfully.
- **Regression suite:** \`543 passed, 2 warnings\` in 155.39 seconds. Python compilation passed. The bundled Android factor-engine smoke and synthetic Android bridge smoke both passed.
- **Live Android four-asset smoke:** passed on \`LIVE_PROVIDER_DATA\`, with exactly four assets and no missing watchlist entries. The live smoke found fresh BTC/ETH quotes, and both USD_IRR and USDT_IRR quotes were fresh and denominated in toman. Provenance and per-source quality diagnostics were present for all four assets. Both fund cutoff checks and point-in-time alignment passed; 2 fund assets were checked and 0 future rows were retained. No future fund or macro observation reached the decision engine.
- **News validation:** the Android RSS bridge returned 40 API-key-free articles across 6 Iranian and 12 international publishers. Some individual publisher feeds were empty for this query but returned normally. Firecrawl was deliberately deferred in this smoke and is **not** counted as validated by this run.
- **Live decision result:** all four final action codes were \`WAIT\`. AYAR and SILVER lacked sufficient directional-factor support. BTC and ETH showed a research \`BUY\` stance, but the final action remained \`WAIT\`: the calibrated Champion probability and minimum directional-evidence gates were not met. A research stance is not a trade authorization. No thresholds were lowered and no signal was fabricated.
- **Learning state:** the live run recorded 4 eligible per-asset observations, with 0 resolved and 4 unresolved outcomes. The learner correctly returned \`insufficient_data\`; the current minimum is 120 resolved observations for each eligible context. The new learning coverage matrix now displays all 24 asset/horizon contexts (4 assets × 6 horizons), including zero-sample contexts, pending/overdue counts, raw-feature eligibility and distance to readiness. The progress bar now receives a normalized \`coverage_fraction\` in [0,1].
- **Verified signed Release APK:** package \`com.mohsen.nova\`, versionName \`15.16.4\`, versionCode \`203\`. The build log confirmed the permanent signer certificate SHA-256 \`72f7ef9b23aebcfb896f13340d51485e44075a2dc8389f9f2ab0e66d3a397ea3\` and package/version metadata.
- **Artifact:** \`NOVA-Android-signed-release\`, ID \`15982482630\`, ZIP size 74,958,236 bytes, artifact SHA-256 \`c9a1c9cfb725ba9071a0ee3df56d249666376241757cb9d3e4d5f1d370876e5d\`. Downloaded and inspected locally: APK size 96,239,605 bytes, APK SHA-256 \`b56e0033b65a76ea50eba03659240fe7927b5d4fe84535da736598e2e9c9754f\`. Both the artifact ZIP and APK archive passed integrity checks. APK contains \`arm64-v8a\` and \`x86_64\` native libraries.
- **Recent unqualified attempts:** #238 failed Python compilation; #239 failed test collection due to Desktop/Android import collision; #240 had one stale release-version assertion; #241 was superseded during final test-invariant correction. They are tracked but do not count as qualified cycles. #242 is the first fully qualified Cycle 20 run.
- **Read-only boundary:** NOVA remains PAPER_ONLY/read-only; this work does not enable or place real orders.
- **Next engineering priorities (Cycle 21+):** improve per-asset/per-horizon Champion coverage using only resolved point-in-time observations; keep action gates fail-closed until independently calibrated models exist; validate Firecrawl with an authorized key and inspect asset-specific economic-news relevance/recency; test the second-AI provider chain on-device where user credentials are available. Missing credentials or samples must remain explicit rather than becoming synthetic evidence.
- **Last fully verified artifact:** \`15982482630\` (Release 15.16.4 / versionCode 203). Mission target is met; further engineering remains open.





Updated: 2026-12-06 (Europe/Berlin)



## Latest validation — December 6, 2026

- Run #235 (GitHub Actions `47581786670`) built and uploaded signed APK version 15.16.1 / versionCode 200. Package, version and permanent certificate verification passed. Artifact `15958163966`, ZIP size 74,945,924 bytes; APK payload 96,239,949 bytes; APK SHA-256 `1e5a14d29e29c7ca2e1641166e93215baea6013a38e7050587568cc8cc1e4554`. APK inspection confirmed arm64-v8a and x86_64 native libraries.
- Run #235 is **failed**, not qualified: Python test job ended `4 failed, 533 passed, 2 warnings`; subsequent factor, bridge and live smoke steps were skipped. Failures: malformed optional source type in new PIT test; stale release metadata assertions (still fixed to 15.16.0/199); stale Gemini default assertion (still 3.7 while runtime is 3.8); ai_router test held an import-time state path across a runtime_config reload. The live smoke module also had import-time environment side effects discovered while isolating this test and is being corrected.
- Cycle 19 remediation: reject invalid optional provider objects with structured diagnostics rather than abort the alignment pass; conservatively exclude date-only same-day daily bars without a verified event time; make the live smoke module safe to import without mutating test environment; add regression tests for no-lookahead and environment isolation; synchronize desktop/Android/Gradle release metadata and correct stale assertions.
- New retry release target: 15.16.2 / versionCode 201. This cycle remains **pending** until full tests, Android bridge checks, live four-asset PIT assertions, signed APK verification and artifact inspection pass.

## Current checkpoint — Cycle 17 verified; Cycle 18 remediation committed, validation pending

- Mission state: active; target remains 20 qualified engineering cycles. Work hours are not measured and are not claimed.
- User-requested baseline is Bootstrap #215, run 46273404212, commit 3e7140bbddfda036dd4940e6c37ade88efbf7e59; all later cycles are based on that source tree.
- Qualified cycles: 17 of 20. Only distinct engineering work with passing regression, Android factor/bridge smoke, live four-asset validation, signed Release package/version/signature checks, and an Artifact counts.
- Cycle 17: commit b89cb22a65d7b2fab82627410f233919ac2d2744; Bootstrap #216 passed. 484 tests passed, 2 warnings; factor, synthetic Bridge and live four-asset validation passed. Release 15.15.3/versionCode 194; Artifact 15316904021.
- Cycle 18 attempt: commit f0ee3e949b52860c0d863f169acabaabf2716125; Bootstrap #217 run 46281272946. Python compilation and signed Release build/package/version/certificate checks passed; Release 15.15.4/versionCode 195 and Artifact 15317772868 were produced. Regression: 483 passed, 6 failed, 2 warnings in 273.42 s. Four new tests loaded Desktop/root modules instead of Android-bundled modules; the Gemini fake was not a real importable module; one UI test detected changed decision-card order/signature. This release is NOT a qualified cycle.
- Cycle 18 remediation now committed for validation: tests load Android Python modules explicitly by file path/module alias; the Gemini fake is a real ModuleType; the existing UI invariant is preserved (DecisionReportCard(decision, gate) remains the primary action card before ResearchStanceCard); detailed AI provider/model/error/attempt data is displayed in a separate card; research direction remains labelled independently from action permission. Planned Release 15.15.5/versionCode 196. Not counted until the next run fully passes.
- AI provider diagnostics stay fail-closed; credentials are redacted. Gemini health check now uses Android REST adapter, with model default gemini-3.8-flash. CI has no private phone credentials, so only the structural path can be tested there; actual keyed API connectivity still needs the on-device read-only health check.
- Firecrawl is used per asset only when automatic news research is enabled and the key exists; filtered results are attached to `web_research`, influence the web evidence score and are added to that asset's independent AI packet. The end-to-end regression now explicitly imports the Android copy.
- Cycle 19: correct the journal's directional metrics for `research_observation` (use stored `research_signal`, not `final_score`); expose per-asset/horizon/regime resolved/pending samples, raw feature coverage, training/validation/holdout status, champion promotion and calibration readiness in the app. Preserve exact horizon and time-ordered validation requirements.
- Cycle 20: authenticated read-only provider checks from the device, final news/Firecrawl/cache/freshness provenance audit, model calibration and four-distinct-asset regression. The app remains paper-only/read-only, no order execution.
- Failed Bootstrap attempts tracked: 9 (#130, #131, #132, #135, #136, #199, #200, #211, #212). Cancelled #202 attempt 1 and #210 tracked separately.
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
