# NOVA — Engineering Mission Status

Last updated: 2026-12-04 (Europe/Berlin)
Repository: https://github.com/mohsen-mozafari/Nova-
Active branch: `fix/opportunity-board-15-17-0`
PR: https://github.com/mohsen-mozafari/Nova-/pull/14
Product: read-only research and BUY / SELL / WAIT assessment for four instruments: عیار (gold fund), سیلور (silver fund), BTC/Nobitex, ETH/Nobitex.
Safety boundary: PAPER_ONLY. NOVA does not place orders or guarantee returns.

## دستور دائمی صاحب پروژه — فقط Release، هرگز Debug

- به درخواست صریح صاحب پروژه در ۴ دسامبر ۲۰۲۶، ساخت APK دیباگ در تمام مسیرها ممنوع است؛ نه در CI، نه در اسکریپت محلی و نه توسط agent.
- تنها APK مجاز، نسخهٔ نهایی Release امضاشده با کلید دائمی NOVA است.
- Workflow اصلی فقط تست/اعتبارسنجی و Release امضاشده را اجرا می‌کند؛ Job ساخت Debug حذف شده است.
- Workflowهای هم‌زمان قدیمی همان PR با شروع اجرای تازه لغو می‌شوند.
- جزئیات الزام در `NOVA_BUILD_POLICY.md` ثبت شده است.

## Current checkpoint

- Latest code commit: `20a42a5ff4876ea000d666daf8db0d9fc767bda7`
- Mission-qualified cycles completed in this session: **0 / 20**
- Workflow runs started in this session: **4**
- Workflow runs completed with failure: **2** (#52, #54)
- Workflow runs still in progress at last inspection: **2** (#53, #55)
- APKs produced: Debug and signed Release for #52, #53 and #54; #55 builds were still running.
- No 20-hour duration or 20 successful cycles is claimed. This status tracks only work verified in the current mission session.
- The previous contents of this file contained inconsistent historical cycle totals (4/20 and 5/20) and an obsolete v15.15.7 checkpoint. Those totals are not carried forward as verified current-session work.

## Workflow ledger

| Run | Commit | Python / integration result | Android builds | Mission qualification |
|---|---|---|---|---|
| #52 — [47217908640](https://github.com/mohsen-mozafari/Nova-/actions/runs/47217908640) | `3bddf0f52a9bd24f5733c35d8fc07ca2c90e0b13` | 535 passed, 1 failed. The only failure was the RSS page test using a double-escaped newline when locating the Kotlin function. Four-asset smoke was skipped. | Debug and signed Release built, package/version/certificate verified, both artifacts uploaded and downloaded. | **Failed** — test assertion defect. |
| #53 — [47218730467](https://github.com/mohsen-mozafari/Nova-/actions/runs/47218730467) | `260fed90f07b9b72a33a9529df488a93d3fb2353` | Full regression step passed. Four-asset / learning-journal smoke was still running at last inspection; final overall result pending. | Debug and signed Release built. Permanent certificate verified. Both artifacts downloaded and APK ZIP contents validated. | **Pending** — do not count until live smoke and overall workflow pass. |
| #54 — [47218914133](https://github.com/mohsen-mozafari/Nova-/actions/runs/47218914133) | `5244f8d9297d1fb5f2e98613e639d78b418ef26b` | 536 passed, 5 failed. These five intentional TDD red tests confirmed fail-open opportunity generation for missing quote time, missing event-risk data, unknown volatility, NaN data quality and event-risk score outside [0,1]. | Debug and signed Release built and uploaded; both downloaded and their APK ZIP structure checked. | **Failed by design** — regression tests exposed defects before implementation. |
| #55 — [47219614829](https://github.com/mohsen-mozafari/Nova-/actions/runs/47219614829) | `20a42a5ff4876ea000d666daf8db0d9fc767bda7` | Full regression suite was running at last inspection after the fail-closed fix. | Debug and signed Release builds were running; artifacts not yet listed at last inspection. | **Pending**. |

## Verified code changes

### Android news page regression tests
- Updated the old test expectation from iterating over all articles to the actual bounded `visibleArticleCount` UI loop.
- The regression now checks that visible articles render before source diagnostics and the expandable diagnostics panel.
- Replaced fragile annotation/newline parsing with function-name boundaries for `NewsPage` and `WebPage`.
- Commits: `3bddf0f52a9bd24f5733c35d8fc07ca2c90e0b13`, `260fed90f07b9b72a33a9529df488a93d3fb2353`.

### Fail-closed research opportunity validation
Five red tests confirmed that the previous implementation could create `WATCH_BREAKOUT` even when critical evidence was missing or malformed. Commit `20a42a5ff4876ea000d666daf8db0d9fc767bda7` now:
- Rejects non-finite or out-of-range data-quality values and values below the 0.70 minimum.
- Requires a named price provider, an explicitly supported `verified` or `historical` timestamp state, and a finite non-negative price age no older than 24 hours.
- Requires event-risk assessment to be present, available, finite and within [0,1]; values at or above 0.80 remain blocking.
- Allows only known `normal` or `elevated` volatility regimes; unknown or extreme states block a research setup.
- Retains `PAPER_ONLY`: a research watch setup is not an order or trade approval.

## Downloaded APKs — local ZIP inspection

All archives below were retrieved from the corresponding GitHub Actions artifact and the extracted APK's ZIP structure was checked locally. This is structural inspection; device installation/runtime testing remains outstanding.

| Run | Artifact | APK file | APK size (bytes) | APK SHA-256 | Local structural result |
|---|---|---|---:|---|---|
| #52 | [Signed Release 15779518544](https://github.com/mohsen-mozafari/Nova-/actions/runs/47217908640/artifacts/15779518544) | `NOVA-15.17.0-release.apk` | 96,274,605 | `fb79112777b848537e8fa4cce54b80170d95d0c5d37f3e8c4652d5ddcbef46ce` | ZIP OK, manifest and DEX present |
| #52 | [Debug 15781190001](https://github.com/mohsen-mozafari/Nova-/actions/runs/47217908640/artifacts/15781190001) | `NOVA-15.17.0-debug.apk` | 100,244,655 | `d5052f5bbb58c667d6fd4535389444e4129fae3e9dc9a3531b2d481784d71394` | ZIP OK, manifest and DEX present |
| #53 | [Signed Release 15781035886](https://github.com/mohsen-mozafari/Nova-/actions/runs/47218730467/artifacts/15781035886) | `NOVA-15.17.0-release-53.apk` | 96,274,189 | `9016e06747f0c483c944d825638c1d53678482266634439f768957f0f136bac3` | ZIP OK, manifest and DEX present |
| #53 | [Debug 15781600584](https://github.com/mohsen-mozafari/Nova-/actions/runs/47218730467/artifacts/15781600584) | `NOVA-15.17.0-debug-53.apk` | 100,245,683 | `a7b1a9100b78bd664f359962e0afa95b7fe93e7d7b45fa37a71cd9fe4abb5f40` | ZIP OK, manifest and DEX present |
| #54 | [Signed Release 15781865779](https://github.com/mohsen-mozafari/Nova-/actions/runs/47218914133/artifacts/15781865779) | `NOVA-15.17.0-release-54.apk` | 96,273,837 | `967f16faf68763faef1ee3b9b4862fd7083c1132229a21f2f1836811f93eed32` | ZIP OK, manifest and DEX present |
| #54 | [Debug 15781915737](https://github.com/mohsen-mozafari/Nova-/actions/runs/47218914133/artifacts/15781915737) | `NOVA-15.17.0-debug-54.apk` | 100,245,327 | `235966cc783e66f0220c18a99ecdd2afea4c728b2a9d22d604e2cd9b49122e93` | ZIP OK, manifest and DEX present |

Release signing verification in the GitHub runner log for #53:
- Package: `com.mohsen.nova`
- versionCode: `200`
- versionName: `15.17.0`
- Permanent release certificate SHA-256: `72f7ef9b23aebcfb896f13340d51485e44075a2dc8389f9f2ab0e66d3a397ea3`
- Runner checked the extracted APK certificate against the configured permanent keystore.

## Outstanding work — continue from the latest branch head

1. Finish #53 live four-asset, RSS-without-Firecrawl, FX freshness, source provenance and learning-journal smoke; record its exact result. Do not mark the run successful if any stage fails.
2. Finish #55 full regression and APK verification after the fail-closed correction. Fix any new red/green discrepancy.
3. Download and inspect #55 Debug and signed Release APKs. Verify package, version and permanent certificate from the runner log.
4. Review the live output asset-by-asset: عیار, سیلور, BTC and ETH. Validate timestamps, price units, provenance, source quality, indicators, event-risk coverage, cross-asset alignment, decision codes and blockers.
5. Investigate why a live smoke step takes substantially longer than the unit suite; preserve its coverage, but apply explicit bounded timeouts and report provider-level timeouts rather than silently accepting incomplete data.
6. Review source freshness / future timestamps, quote fallback policy, RSS publisher quality, event-risk evidence coverage and the no-fabricated-analysis path.
7. Review model training, calibration, out-of-sample validation and Champion registry separately from read-only inference. Never enable uncalibrated probability output or manufacture BUY/SELL proposals.
8. Add a distinct, meaningful code/test change for each subsequent qualifying cycle. Each cycle requires a successful full workflow, passing full regression and live smoke, a verified signed Release APK downloaded and inspected, and Debug APK availability. Repeated reruns or documentation-only commits do not count.
9. Continue until 20 qualifying cycles are truly complete or the current environment prevents further execution; record the exact stopping point.

## Continuation rule

At the start of a later session, read this file first, then inspect the current PR head and latest GitHub Actions state. Resume from the newest commit, not from stale historical notes. Do not claim background work, elapsed hours, passed tests, APK downloads, or completed cycles unless confirmed by GitHub and local artifact inspection.
