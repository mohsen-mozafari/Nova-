# NOVA autonomous engineering mission

Updated: 2026-11-29 (Asia/Baku)

## Current checkpoint

- Mission state: active; work is performed only during an active ChatGPT execution session.
- Current cycle: 1 — implementation committed; GitHub Actions result pending.
- Last source baseline: `9f9cc51cdf5632cb7215124e0c62365869fe5485` on `main`.
- Last mission commit: pending GitHub commit creation.
- Successful qualified cycles: 0.
- Failed workflow attempts during this mission: 0.
- Baseline observed before this mission: Android bootstrap run #127 failed at regression tests (3 failures / 410 passes); live market-data diagnostic run #17 passed. These are historical baseline runs, not mission-cycle counts.
- Last APK artifact: none from run #127; build steps were skipped after regression-test failure.

## Cycle 1 — research-signal confidence and PIT news diagnostics

Changes prepared:
- Preserve a qualified chart-led BUY/SELL/WAIT stance when optional news or web evidence is missing, while clearly labelling partial context.
- Separate directional strength from evidence confidence; evidence strength is now adjusted by evidence coverage and data quality is reported separately.
- Correct the displayed methodology so 75% is a full-context target, not a misleading hard gate.
- Expose supplied, deduplicated, relevant and future-filtered article counts in the Android news scorer.
- Reconcile regression tests with the intended chart-led policy and ensure the future-news test uses economically relevant gold headlines.

Validation to perform:
- Run the focused regression tests and full pytest suite in GitHub Actions.
- Confirm the Android factor and bridge smoke tests run.
- Confirm Gradle assembles an APK, the APK metadata/signature checks pass, and the artifact is uploaded.
- Inspect the new workflow's logs and artifact before counting the cycle as successful.

## Known work remaining

1. Review live data integrity/freshness for all four instruments (عیار, سیلور, BTC, ETH).
2. Audit Android provider fallback and API outage handling.
3. Validate source relevance, recency, duplicates and asset attribution in news/web research.
4. Audit technical indicators, multi-horizon agreement, cross-asset context and calibrated probabilities.
5. Verify risk gates and ensure no synthetic/demo data reaches live decision paths.
6. Improve independent AI opinion validation and contradiction handling.
7. Review mobile UI evidence cards, source links, and four-asset result ordering.
8. Run live diagnostic with explicit data freshness and provenance assertions.
9. Continue with distinct, tested changes and real APK builds. Do not count re-runs without a new engineering change as additional cycles.

## Accounting rules

A cycle counts only when a distinct engineering change is committed, relevant tests pass, the Android APK is built and verified, and a downloadable artifact exists. Workflow success without an APK or without tests does not qualify. No time or cycle count is inferred from elapsed wall-clock time.
