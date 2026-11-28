# NOVA autonomous engineering mission

Updated: 2026-11-29 (Asia/Baku)

## Current checkpoint

- Mission state: active; execution occurs only during an active ChatGPT session.
- Current cycle: 2 — provenance serialization, UI visibility and live diagnostic assertions; commit and CI pending.
- Last baseline before mission: `9f9cc51cdf5632cb7215124e0c62365869fe5485`.
- Last completed mission source commit: `c4949ae5f41f12989c5afdd93e8e678f4717824e`.
- Qualified successful cycles: 1 of the requested 20.
- Failed workflow attempts during this mission: 0.
- Baseline history: bootstrap run #127 failed 3 regressions (410 passed); live diagnostic #17 succeeded. These are pre-mission historical runs.
- Latest APK run: bootstrap #128, run ID `46194648571`, conclusion success.
- Latest live diagnostic: #18, run ID `46194648632`, conclusion success.

## Cycle 1 — partial-evidence research and point-in-time news diagnostics

Source commit: `c4949ae5f41f12989c5afdd93e8e678f4717824e`.

- Kept chart-led research direction available when optional news/web is unavailable, with explicit partial-context labels and confidence distinct from success probability.
- Separated directional strength from evidence-strength/coverage and exposed full-context target.
- Added supplied/deduplicated article counts and excluded future-news diagnostics.
- Updated regression fixtures and expectations.
- Bootstrap #128 passed full regression suite, Android factor smoke, Android bridge smoke, Gradle build and package/signature checks.
- Live diagnostic #18 passed with all four real instruments and research signals, without synthetic data or external AI keys.
- Artifact: `NOVA-Android-debug-APK`, artifact ID `15283576270`, 78,110,543-byte ZIP; downloadable until 2026-12-12T22:07:49Z.
- Extracted APK: `app-debug.apk`, 99,404,745 bytes; SHA-256 `9c2b94507ca64992e5df3fb21905b528540b38a50084c90836cce9d23bda1fcd`.
- APK identity: `com.mohsen.nova.debug`, versionCode 175, versionName `15.12.0-debug`, compile SDK 36, arm64-v8a and x86_64. GitHub apksigner verified v2 signature and one debug signer.
- Installation caveat: signer differs from prior installed debug artifact; uninstall previous debug build before installing this artifact. This is not a stable release-signing setup.
- Live data findings: the four assets returned actual data and research signals; metal quotes were verified but stale/market-closed, BTC and ETH quotes were fresh/live. All four final trade gates correctly remained blocked because calibrated probability models were unavailable. Optional USDT/IRT historical requests returned HTTP 403.

## Cycle 2 — provider provenance through serialization and UI

Confirmed issue from the actual live diagnostic #18:
- `watchlist_analysis.py` sets `metadata.data_source` for BTC/ETH and `metadata.data_sources` for the local metal/fund analyses.
- `nova_services._serialize_report` omitted both fields, so the JSON exposed null provenance for every asset.
- `MainActivity.kt` rendered source quality but not the active history-provider lineage.
- The live smoke printed provenance but did not fail when it was absent.

Changes prepared in the current working commit (pending):
- Add a serializer regression test.
- Retain both provenance maps in the JSON bridge.
- Display TSETMC/Yahoo Finance/Nobitex and crypto primary/fallback provider metadata in the expandable UI evidence section.
- Make the live four-asset diagnostic require nonempty provenance for all four assets.

Validation pending:
- Full pytest suite, Android smoke tests, APK build, apksigner/package checks, and live diagnostic with the new strict provenance assertion.

## Known remaining engineering work

1. Audit all four assets' data freshness, source quality, currency/unit correctness and point-in-time consistency.
2. Improve USDT/IRT macro history fallback only after vetting provenance, timestamps, coverage and licensing.
3. Audit Nobitex/Binance quote fallback when exchange trade timestamps are missing.
4. Validate news source credibility, recency, duplicates and asset attribution.
5. Audit technical indicators, multi-horizon agreement, cross-asset context and calibrated probabilities.
6. Strengthen AI input sanitization, output schema validation, source citations and contradiction handling.
7. Verify production-vs-demo isolation and ensure no synthetic data reaches live decision paths.
8. Review four-asset ordering, source links and compact mobile UI.
9. Keep running distinct test/build/review cycles with real artifacts.

## Accounting rules

A cycle counts only when a distinct meaningful code change is committed, relevant tests pass, an Android APK is built and signature/package checks pass, and a downloadable artifact exists. Re-runs without new engineering changes do not count as new cycles. Failed attempts are recorded, not counted as successes. No working hours are inferred from elapsed wall time.
