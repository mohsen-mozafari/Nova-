# NOVA autonomous engineering mission

Updated: 2026-11-29 (Asia/Baku)

## Current checkpoint

- Mission state: active; execution occurs only during an active ChatGPT session (no background work is claimed).
- Current cycle: 3 — timestamp-validated crypto quote fallback and APK version bump; source changes committed, CI pending.
- Source baseline before mission: `9f9cc51cdf5632cb7215124e0c62365869fe5485`.
- Last completed mission commit: `e056709921cdf3cffdff60555e81de1e9fca7df1`.
- Qualified successful engineering cycles: 2 of the requested 20.
- Failed mission workflow attempts: 0.
- Pre-mission baseline: Bootstrap #127 had 410 passed / 3 failed; live diagnostic #17 passed.

## Cycle 1 — partial-evidence research and point-in-time news diagnostics

Commit: `c4949ae5f41f12989c5afdd93e8e678f4717824e`.

- Chart-led research direction remains available when optional news/web context is unavailable, with explicit partial-context labels.
- Directional strength is separated from evidence strength/confidence; 75% is a full-context coverage target, not a hard directional gate.
- News scorer reports supplied/deduplicated/relevant article counts and future-filtered articles.
- Bootstrap #128 (`46194648571`) succeeded: 413 passed, 2 warnings; factor/bridge smoke tests passed; Gradle build and APK signature/package verification passed.
- Live #18 (`46194648632`) succeeded against all four real assets without synthetic data.
- Artifact `15283576270`, `NOVA-Android-debug-APK`, 78,110,543-byte ZIP. APK `com.mohsen.nova.debug`, versionCode 175, versionName `15.12.0-debug`, 99,404,745 bytes, SHA-256 `9c2b94507ca64992e5df3fb21905b528540b38a50084c90836cce9d23bda1fcd`; v2 signature valid; arm64-v8a and x86_64.
- Debug signing certificate differs from previously installed debug artifact; uninstall/reinstall required.
- Live observations: BTC/ETH quotes had fresh verified Nobitex event timestamps; gold/silver timestamps were verified but market-closed/stale. No asset had a calibrated champion probability; risk gate correctly blocked trade actions. Optional USDT/IRT history returned Nobitex HTTP 403.

## Cycle 2 — preserve provider provenance through Android serialization/UI

Commit: `e056709921cdf3cffdff60555e81de1e9fca7df1`.

- Preserved `data_source` and `data_sources` metadata in the Android JSON serializer.
- Rendered asset history/provider/fallback provenance in the expandable evidence section.
- Added a serializer regression test and made the live diagnostic fail if any asset lacks provider provenance.
- Bootstrap #129 (`46195286347`) succeeded: 414 passed, 2 warnings in 193.74s; Python compile, Android factor smoke, bridge smoke and Gradle build all passed.
- Gradle build succeeded in 1m 8s; APK package/signature check passed.
- Live #19 (`46195286316`) succeeded with `provenance_validation.ok=true` and no missing assets.
- Artifact `15283491829`, `NOVA-Android-debug-APK`, ZIP 78,109,451 bytes. APK versionCode 175, versionName `15.12.0-debug`, 99,403,537 bytes, SHA-256 `50606e20e49b842a59e722400eb544497a53618539c9728956fe35ff7092eb8a`; v2 signature valid; arm64-v8a and x86_64.
- Debug certificate changed again; previous Debug app needs uninstall/reinstall. Stable release signing still requires configured keystore secrets.
- Live issue remains: optional USDT/IRT macro history from Nobitex returned HTTP 403; no calibrated probability models were available.

## Cycle 3 — timestamp-aware BTC/ETH spot quote fallback

Changes committed; validation pending:
- If Nobitex spot stats return a nominal price but its trade timestamp is missing, invalid, future-skewed or older than 24 hours, try a public Binance ticker.
- Accept Binance only with a positive quote and a credible exchange event timestamp no more than 5 minutes in the future and no older than 24 hours.
- If Binance is unavailable/stale, retain the Nobitex RLS-to-Toman quote but mark it non-live and expose the fallback reason.
- Preserve currency units explicitly (Toman for Nobitex, USDT for Binance); do not combine or convert an unverified FX rate.
- Added three regression tests for missing timestamp + fresh fallback, stale Binance rejection, and stale Nobitex + fresh Binance.
- Bumped Android versionCode to 176 and versionName to 15.12.1 so subsequent APK artifacts are distinct.

Validation pending:
- Full pytest suite, Android factor/bridge smoke tests, Gradle build, APK package/signature checks and live diagnostic #20.

## Remaining engineering work

1. Audit all four assets for data freshness, unit correctness, stale/future timestamp handling and point-in-time alignment.
2. Add a vetted optional USDT/IRT historical fallback; retain HTTP 403 diagnostics and do not silently substitute low-quality estimates.
3. Audit provider outage handling and cross-market feature completeness.
4. Verify news source credibility, recency, duplication and per-asset relevance.
5. Audit technical indicators, multi-horizon agreement and cross-asset context.
6. Investigate champion model coverage and out-of-sample calibration for each asset without training on live request data or weakening the trade gate.
7. Harden AI evidence sanitization and schema/source validation across every provider route.
8. Verify that synthetic/demo data cannot enter any live decision path.
9. Review four-asset ordering and compact source-attributed evidence presentation in the mobile UI.
10. Continue with distinct engineering changes; each cycle requires relevant tests, a successful APK build/signature check, a downloadable Artifact and live checks where applicable.

## Accounting rules

A cycle counts only when a distinct meaningful code change is committed, relevant tests pass, an Android APK is built and package/signature checks pass, and a downloadable Artifact exists. Re-runs without a new engineering change do not count as new cycles. Failed attempts are recorded separately. No working hours are inferred from elapsed wall time.
