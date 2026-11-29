# NOVA Android 15.15.7 — Learning Memory and Release Reliability

- Corrected the Android updater to query published stable GitHub Releases instead of relying on the unpublished Actions artifacts endpoint. It compares the installed package version with the latest stable APK release and suppresses same-version/older downloads.
- Replaced the hard-coded Debug banner with runtime detection of the actual installed package build type and version.
- Removed report-wide trade-gate suppression of all learning journal records. Each asset may now persist a research-only NO_ACTION observation when its own raw factors, source quality, price timestamp and data quality meet explicit requirements. BUY/SELL gates remain unchanged.
- Preserved raw factor scores/weights, source quality, horizon and observation timestamp in the analysis archive. A guarded backfill imports only complete live four-asset archive rows with raw features; older archives that stored only transformed scores are excluded to avoid feedback leakage.
- Deduplicated repeated journal observations by asset, market timestamp, horizon, observation type and raw-factor fingerprint.
- Added honest learning counters: total observations, resolved outcomes, unresolved observations, recovered raw archive rows and minimum sample requirements. No outcomes are invented.
- Added live four-asset decision matrix output with research stance, score, final decision, risk-gate reason, factor support and trade quality. The existing WAIT gates and calibrated-probability requirements are not relaxed.
- Updated release metadata to versionCode 198 / versionName 15.15.7.

Validation required before publication: full pytest suite, bundled Android compile, live read-only four-asset smoke, signed Release build, package/version check, permanent signing-certificate verification, APK artifact inspection, and GitHub Release publication.

- Replaced the retired Cloudflare Llama 3.1 fallback model with the active Llama 3.3 70B fast model and added Android regression tests for default/override provider configuration.
