# NOVA autonomous engineering mission status

Last updated: 2026-11-29
Repository: https://github.com/mohsen-mozafari/Nova-
Default branch: main
Last source commit at checkpoint: d6d3d0bb889f322ac48fcd36a8838a49d6e59171
Mission scope: Android four-asset analysis (gold fund, silver fund, BTC, ETH), data provenance, independent evidence, final BUY/SELL/WAIT output, risk gates, regression suite, signed Release APK.

## Verified workflow history during this work

| Workflow run | Commit | Release APK job | Regression job | Overall result |
|---|---|---:|---:|---|
| #217 / 46281272946 | f0ee3e949b52860c0d863f169acabaabf2716125 | Passed; signed APK verified and uploaded | 483 passed, 6 failed | Failed |
| #218 / 46282280606 | 234db48e9a425853b25d741094b66c7673339ff5 | Passed; signed APK verified and uploaded | 487 passed, 2 failed | Failed |
| #219 / 46282897462 | d6d3d0bb889f322ac48fcd36a8838a49d6e59171 | Passed; signed APK verified and uploaded (artifact 15318723141) | Running at checkpoint; not yet counted | In progress |

Qualifying complete cycles: 0 of 20. A workflow is not counted as a successful cycle until the complete Actions run succeeds and the resulting signed APK is independently inspected. No 20-cycle or 20-hour claim is made.

## Latest source changes

- Only a fitted, calibrated, finite probability in [0, 1] is allowed through the Android watchlist probability attachment.
- An unavailable/unfitted probability model no longer reuses a technical factor score as a second independent model vote.
- Agreement coverage reflects sources actually present; missing model evidence cannot be presented as model/technical agreement.
- Profitability probability and expected-return fields are hidden when the probability model fails its full health checks.
- Android JSON serialization adds a risk-gated decision_code (BUY, SELL, WAIT); WAIT is the safe default.
- AI remains a challenger/advisory source and receives no ensemble weight before independent source-trust calibration.

## Known problems / current checkpoint

- The Android UI still needs to be aligned with the explicit decision_code and must translate partial/agree/disagree, normal/elevated/extreme, model status, and risk-gate messages into Persian. This is the focus of the next commit.
- Workflow #218 had two remaining failures: the Gemini REST probe test used a synthetic module rather than the actual bundled adapter; the Firecrawl test could import a cached desktop news parser. The next commit replaces the Gemini test with a deterministic HTTP mock against the actual Android REST adapter and pins the Android news parser in that test.
- Real API availability, rate limits and user-supplied credentials cannot be inferred from CI compilation. The app must report missing keys or provider failures as unavailable, not fabricate AI evidence.
- Probability models for each of the four instruments must be checked against real OOS/calibration and champion-health metadata. A missing/unfitted model is not repaired by pretending it is fitted; its final recommendation is WAIT.
- Need run the smoke tests for the four specific instruments and inspect data freshness, timestamp alignment, currencies/units, fallbacks and news attribution in the APK-equivalent bridge.

## Artifact and remaining tasks

- Latest verified release artifact: workflow #219, artifact ID 15318723141, name NOVA-Android-signed-release. APK package/signature verification step passed; binary download and local integrity inspection remain to be done for this artifact.
- Earlier verified-but-pre-fix APK: workflow #217 artifact ID 15317772868; extracted locally as NOVA-Android.apk, SHA-256 f0a03de9a69678571b722005495f0e5b573197709789fbca022dec0ef30580da. It predates the engine hardening commit and is not the latest corrected APK.
- Next: finish UI/result translations; run the new decision-contract tests; read and fix all current Actions failures; build, download and verify the corrected APK; then continue through four-asset live/read-only smoke checks and remaining data/model issues.
