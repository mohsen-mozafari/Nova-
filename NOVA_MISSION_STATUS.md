# NOVA autonomous engineering mission status

Last updated: 2026-11-29
Repository: https://github.com/mohsen-mozafari/Nova-
Default branch: main
Last source commit at checkpoint: 0a0428fb037b50927524ce28ac9fb55fcab428b6
Mission scope: Android four-asset analysis (gold fund, silver fund, BTC, ETH), data provenance, independent evidence, final BUY/SELL/WAIT output, risk gates, regression suite, signed Release APK.

## Verified workflow history during this work

| Workflow run | Commit | Release APK job | Regression job | Overall result |
|---|---|---:|---:|---|
| #217 / 46281272946 | f0ee3e949b52860c0d863f169acabaabf2716125 | Passed; signed APK verified and uploaded | 483 passed, 6 failed | Failed |
| #218 / 46282280606 | 234db48e9a425853b25d741094b66c7673339ff5 | Passed; signed APK verified and uploaded | 487 passed, 2 failed | Failed |
| #219 / 46282897462 | d6d3d0bb889f322ac48fcd36a8838a49d6e59171 | Passed; signed APK verified and uploaded (artifact 15318723141) | 487 passed, 2 failed | Failed |
| #220 / 46283548361 | 40c70f34297c920f0dfcd3d2e366a5a3b1963551 | Failed at Kotlin compile due duplicated diagnostic helper declaration | Cancelled after replacement run | Failed |
| #221 / 46283758222 | 89b4f4ade2363fe4fee7abee96af6e5c0e5e63b0 | Superseded while fixing missing Compose annotation | Cancelled | Failed |
| #222 / 46284064797 | 29bfb223fcdc9bcf4d175e3ced7723516b54439b | Superseded by serializer/action-type fix | Cancelled | Failed |
| #223 / 46284308288 | 0a0428fb037b50927524ce28ac9fb55fcab428b6 | Passed; signed APK verified and uploaded (artifact 15319054213) | 492 passed, 1 failed (fixture omitted train_all_horizons stub) | Failed |
| #224 / 46285135641 | 2314c47115e3eeeb37487eac981a0c43b90513b8 | Passed; signed APK verified and uploaded (artifact 15320185919) | 494 passed, 2 warnings; factor engine, synthetic bridge, live 4-asset analysis all passed | **Success** |

Qualifying complete cycles: 1 of 20. Workflow #224 is the first complete passing cycle in this session. A workflow is not counted as a successful cycle until the complete Actions run succeeds and the resulting signed APK is independently inspected. No 20-cycle or 20-hour claim is made.

## Latest source changes

Workflow #224 completed successfully: 494 regression tests passed (2 warnings), Python compilation passed, Android factor-engine smoke passed, synthetic Android bridge smoke passed, and APK-equivalent live analysis passed for all four assets. Both jobs and the full workflow concluded SUCCESS.

- Only a fitted, calibrated, finite probability in [0, 1] is allowed through the Android watchlist probability attachment.
- An unavailable/unfitted probability model no longer reuses a technical factor score as a second independent model vote.
- Agreement coverage reflects sources actually present; missing model evidence cannot be presented as model/technical agreement.
- Profitability probability and expected-return fields are hidden when the probability model fails its full health checks.
- Android JSON serialization adds a risk-gated decision_code (BUY, SELL, WAIT); WAIT is the safe default.
- AI remains a challenger/advisory source and receives no ensemble weight before independent source-trust calibration.

## Known problems / current checkpoint

- The Android decision UI now renders explicit BUY/SELL/WAIT, including on the main watchlist summary, and translates model health, source agreement and volatility statuses. Workflows #220/#221 exposed a duplicated helper and a missing @Composable annotation; both were identified from Kotlin logs. A further engine serialization defect was found: the computed action_type had not been copied into FinalDecision, so BUY/SELL could be lost as NO_ACTION. This is fixed in the next source commit and covered by an end-to-end decision serializer test.
- Workflow #223 passed both APK build/signature/package verification and the updated Gemini REST / Firecrawl tests; 492 regression tests passed. One new probability-attachment test failed because its fake model module omitted the train_all_horizons symbol required by the production import; the production probability guard behaved correctly. The fixture now supplies that symbol.
- Real API availability, rate limits and user-supplied credentials cannot be inferred from CI compilation. The app must report missing keys or provider failures as unavailable, not fabricate AI evidence.
- Probability models for each of the four instruments must be checked against real OOS/calibration and champion-health metadata. A missing/unfitted model is not repaired by pretending it is fitted; its final recommendation is WAIT.
- Need run the smoke tests for the four specific instruments and inspect data freshness, timestamp alignment, currencies/units, fallbacks and news attribution in the APK-equivalent bridge.

## Artifact and remaining tasks

- Latest downloaded and inspected artifact: workflow #224, artifact ID 15320185919, extracted to /mnt/data/NOVA-Android-horizon-diagnostics.apk; 96,161,005 bytes; SHA-256 0867a717dd929e2d254ea0f37bf08442eea730e9b03f9db3f3bd44cae5458426. APK zip integrity and v2 signing block passed local inspection; GitHub Actions package/version/permanent-certificate verification passed. Package com.mohsen.nova, versionCode 196, versionName 15.15.5. Full regression workflow failed only on the test fake import described above.
- Earlier verified-but-pre-fix APK: workflow #217 artifact ID 15317772868; extracted locally as NOVA-Android.apk, SHA-256 f0a03de9a69678571b722005495f0e5b573197709789fbca022dec0ef30580da. It predates the engine hardening commit and is not the latest corrected APK.
- Live #224 outcomes: all four assets produced explicit WAIT. Reasons: all four lacked a fitted, calibrated Champion probability model (risk_gate=blocked:model:not_fitted). Gold and silver chart evidence coverage was 0.60, with news/web absent or below quality threshold; BTC/ETH coverage was 0.85 with small chart/news directional scores and no asset-specific web score. Data/source validation passed for all four. Gold/silver used verified TSETMC trade quotes; BTC/ETH used live Nobitex quotes; the USD/USDT FX pair was fresh in IRR-to-Toman units and USDT was cross-checked by Bitpin at 0.238% divergence. This run does not establish a BUY or SELL signal; it establishes that WAIT is the only model-valid action with the currently absent Champion models.
- Next: improve remaining Persian diagnostics; design an explicit research-only four-asset model training/validation workflow that persists only Champions passing OOS/calibration gates; inspect how its outputs can be delivered safely into Android model registry; continue signed APK validation cycles.


## Additional research-path correction (prepared after cycle #224)

- The research-fit branch of Android `_attach_probability` previously called `fit_all_horizons` directly. That calculated candidate models but bypassed `model_service.train_all_horizons`, so candidate files were not registered or promoted and could never be reused by normal inference.
- The branch is being changed to require explicit `DECISION_MODE=research`, reject point-in-time historical replay, call `train_all_horizons` (candidate registry + OOS gates + promotion), then re-read only promoted Champions through the read-only inference function.
- Normal asset refresh now defaults to champion inference and passes its `as_of` timestamp through to registry PIT selection.
- Test coverage exercises persisted/promotion metadata and proves training is not invoked by default or outside research mode.
- This change is not yet counted as a successful workflow/Build cycle.
