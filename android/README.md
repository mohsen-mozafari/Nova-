# NOVA Android 15.16.2 — point-in-time analysis hardening

NOVA embeds the Python research core inside the APK using Chaquopy. The UI is native Jetpack Compose. Calculations and local state run on the phone; no NOVA server is required.


## 15.16.2 — strict daily-bar cutoff and regression hardening

- Date-only daily OHLCV bars for the decision day are withheld unless the feed provides an explicit event/trade timestamp proving availability before the cutoff.
- Invalid input objects are rejected with source diagnostics instead of aborting the entire multi-source alignment pass.
- Android and desktop Python release metadata are synchronized at versionCode 201 / versionName 15.16.2.

## 15.16.1 — point-in-time market alignment

- Before Iranian gold/silver analysis, every fund and macro input is sliced to the same decision cutoff; a TSETMC row with an explicit last-trade time is evaluated by that event time, not its midnight date.
- Post-cutoff FX and macro observations are excluded before factor calculation, model inference, source-quality scoring, evidence snapshots and the optional independent AI packet.
- The report stores per-source included/future/invalid row counts so excluded future context is visible without being allowed to influence a result.
- Added Android-specific regression cases for future same-day TSETMC trades, future-dated macro candles, empty post-cutoff sources and fail-closed missing timestamps.
- Android package metadata: versionCode 200 / versionName 15.16.1.

## 15.16.0 — shared market news, adaptive learning and journal redesign

- The Android news tab and market-analysis engine now consume the same asset-filtered Iran + international publisher snapshot.
- Added first-class USD/DXY news filtering, per-asset BTC/ETH news filters, additional Iranian and international publishers, and visible low-volume warnings.
- News evidence is passed to the factor engine only after relevance and timestamp filtering; fewer than two valid headlines leaves the news factor inactive.
- Learning trains regime-specific champions plus a separately validated symbol+horizon pooled fallback, reducing fragmentation without mixing another asset or silently borrowing a different regime's weights.
- Default learning threshold is 100 resolved real outcomes per symbol/horizon; promotion still requires chronological holdout, embargo, cost-aware evaluation and baseline superiority.
- The hamburger menu is compact and right-anchored in the Persian layout; the tools page no longer repeats the primary Analysis and News tabs.
- The decision journal is reorganized around outcome status, learning progress, manual outcome entry and model evaluation.
- Android package metadata: versionCode 199 / versionName 15.16.0.

## 15.15.7 — learning memory and release reliability

- Release/Debug status is detected from the installed Android package instead of hard-coded release-page text.
- Cloudflare fallback now defaults to the active `@cf/meta/llama-3.3-70b-instruct-fp8-fast` Workers AI model; `CLOUDFLARE_MODEL` remains configurable.
- The updater discovers stable GitHub Releases, compares semantic versions, and offers only a newer APK asset.
- Valid per-asset research observations are journaled even when a separate report-wide trade gate blocks BUY/SELL; observation rows remain NO_ACTION.
- The learning archive retains raw factor scores/weights, source quality, analysis timestamp and horizon. A guarded backfill imports only complete live four-asset archive rows with raw features; older archives that kept only transformed scores are excluded to avoid feedback leakage.
- Duplicate observations from the same market timestamp and raw feature snapshot are deduplicated.
- Learning UI separates total observations, resolved outcomes, unresolved rows and safely recovered archive rows. Champion promotion still requires independent walk-forward validation and baseline superiority.
- Live four-asset smoke output exposes each asset's WAIT reason, factor score, aligned factor count and support percentage without weakening safety thresholds.
- Android package metadata: versionCode 198 / versionName 15.15.7.

## 15.11.6 — quality-gated evidence coverage

- Evidence categories only count toward the 75% directional coverage threshold when at least one component in that category has quality >= 0.35.
- Low-quality news (e.g. quality 0.05) no longer contributes a false 25% coverage credit or supports BUY/SELL.
- Excluded factors remain visible with an explicit exclusion reason and zero effective weight.
- Added regression coverage for low-quality news exclusion.
- Historical Android package metadata: versionCode 171 / versionName 15.11.6.

- Nobitex recent-trade size fields are normalized across amount, volume, quantity, qty and vol.
- Missing trade size no longer interrupts exchange timestamp extraction; buy/sell volume falls back safely to zero when unavailable.
- Regression coverage includes real-world payloads without the amount field.
- Android package metadata is synchronized to versionCode 170 / versionName 15.11.5.

- The research direction is explicitly labelled as research, not as a trade instruction.
- The final gated engine decision (BUY / SELL / WAIT), its reason and risk-gate state are now visible directly on the asset card, without opening advanced details.
- TSETMC live and historical quotes now expose whether the last-trade timestamp is verified, historical-only or unverified.
- Android package metadata is synchronized to versionCode 169 / versionName 15.11.4.

- BUY/SELL research stances require at least 75% evidence coverage; chart-only output (60%) is WAIT.
- Web research is queried independently for Ayar, Silver Fund, BTC and ETH. A search packet cannot be reused for a different asset.
- Each active factor exposes its score, effective weight, quality, provider/source and detail in the Android report.
- Nobitex prices remain in toman after RLS-to-toman conversion, but are called live only when the trade endpoint supplies an exchange timestamp. Binance uses the public 24h ticker closeTime.
- Historical fallback prices carry the candle timestamp and are explicitly not live.
- TSETMC prices remain in rial and the UI also displays the equivalent toman value (rial / 10).
- Android package metadata is synchronized to versionCode 168 / versionName 15.11.3.

- The four main asset recommendations now appear as compact, consecutive cards. Full risk, model, factor, chart and source diagnostics are available through a per-asset disclosure control.
- Primary cards use a darker translucent surface with restrained gradient edges, while preserving the native Jetpack Compose implementation and Persian RTL layout.
- Nobitex recent-trade data now exposes the actual latest exchange timestamp in UTC and epoch milliseconds; the client does not substitute HTTP receipt time.
- News image fallbacks use bounded parallel Open Graph lookups, reducing the sequential wait when RSS items omit thumbnails. Publisher-provided thumbnails remain preferred.
- Android version metadata, the Python runtime version and the CI APK package assertion are synchronized at versionCode 167 / versionName 15.11.2.

## 15.10.1 — Android runtime and Iranian news hotfix

- Register the bundled NumPy-only estimator compatibility layer under the public and persisted `sklearn.*` module paths used by NOVA champion artifacts. This keeps the Android runtime independent of the unavailable scikit-learn wheel while allowing supported saved estimators to be deserialized.
- Replace Google News `site:` queries for Iranian publishers with the direct public RSS feeds of IRNA, ISNA and Tasnim. Each publisher is fetched independently; failures and article counts are returned as source health diagnostics.
- The News page reads general headlines directly from those three publishers. Market-specific Persian relevance filtering remains limited to the analysis/news-factor path.
- Preserve the historical replay time guard when the direct Iranian RSS helper is called from analysis code.

## 15.10.0 — usability, source transparency and local analysis

- Replaced the translucent/glowing dashboard treatment with a flatter, consistent dark palette, stronger text contrast, smaller navigation and feature glyphs, and simpler cards.
- The latest report is shown directly below the run button on both Home and Analysis. When providers fail, the report retains the provider name and error instead of returning an unexplained empty watchlist.
- BTC and ETH history requests are isolated per asset. One failed pair no longer discards the other asset's usable observations. Incomplete watchlists remain observation-only and cannot pass the full decision gate.
- Nobitex hourly history now uses conservative 20-day windows (480 bars) instead of fixed 7-day windows; a 180-day daily series can be requested in one window. The underlying adapter still enforces its 499-bar ceiling.
- Settings includes an on-demand live diagnostic for BTC/ETH USDT and IRT quotes from Nobitex, plus the عیار and سیلور TSETMC paths. These are public read-only endpoints and require no exchange API key.
- The news reader balances results across IRNA, ISNA, Tasnim, CoinDesk, Mining.com and Kitco News. It shows per-publisher article counts, missing publishers and connection errors; a failed publisher is not reported as connected.
- The deterministic on-device analysis remains independent of AI-provider and Firecrawl keys. AI services provide an optional second opinion; Firecrawl adds optional web research.

## Complete research report and on-device engine V2

The Android report now exposes each asset's final arbiter decision, evidence-gate status, available short/medium/long model diagnostics, factor-by-factor weighted contributions, source freshness, event risk, AI second opinion, learning context and cross-market quote diagnostics. The Tools hub makes backtest, journal/learning, model registry, paper state, web research, connection health, updates and guide pages directly visible.

The deterministic multi-factor engine adds EMA trend structure, relative-volume confirmation and a non-directional volatility regime. Extreme volatility blocks a directional decision; elevated volatility attenuates its confidence diagnostic. These additions do not generate probabilities. Only separately fitted and calibrated out-of-sample probability models may be presented as calibrated probabilities.

## Live research and news integration

The default analysis path uses real provider data (`LIVE_PROVIDER_DATA`), with synthetic data disabled by default. Home/analysis requests enable news factors and Nobitex order-book checks; when a Firecrawl key is configured, one combined web/news search is added to the independent AI evidence packet and cached for 15 minutes. The watchlist validator checks all four required instruments (عیار، سیلور، BTC، ETH). Incomplete data or missing required evidence must be reported as NO_TRADE / incomplete; it is never converted into a complete four-asset signal.

NOVA remains **read-only research / paper-only**: the app does not submit orders and the paper-only execution guard is intentionally retained. Live market data is not the same as live trading.

## Market and news providers

- Nobitex public endpoints supply BTC/ETH quotes in USDT and IRT. No private API key is required.
- TSETMC public endpoints supply listed-fund history for عیار. No private API key is required.
- سیلور uses its configured public commodity/fund data path. No private API key is required in NOVA settings.
- Public RSS/search news covers IRNA, ISNA and Tasnim, plus CoinDesk, Mining.com and Kitco News. News does not require NewsAPI.
- Firecrawl provides web search and page extraction. A Firecrawl API key is required only for this optional research feature.

## AI fallback

The second-opinion router attempts configured providers in order: Gemini, xAI/Grok, Cloudflare Workers AI and OpenRouter. Each key is optional. Failed providers are skipped and the next configured provider is attempted. When all providers fail, the research result is neutral/unavailable according to the fail-open policy. AI output is not an order or a profit probability.

## Secure settings

Keys are encrypted locally with AES-GCM using Android Keystore. They are passed to Python in memory and are not included in source control. The UI explains which integrations need keys; public market data and RSS news do not.

## Build and validation

The main CI workflow is `.github/workflows/bootstrap-android.yml`. It runs Python regression tests, checks the Android bridge in synthetic test mode, builds the debug APK for `arm64-v8a` and `x86_64`, and verifies APK signature and package metadata.

## Stable signed updates

The tag workflow `.github/workflows/android-release.yml` publishes a signed APK on tags such as `v15.8.0`. A stable signing keystore must be created once and stored only as GitHub Actions repository secrets:

- `NOVA_ANDROID_KEYSTORE_BASE64`: base64-encoded keystore file
- `NOVA_ANDROID_KEYSTORE_PASSWORD`: keystore password
- `NOVA_ANDROID_KEY_ALIAS`: key alias
- `NOVA_ANDROID_KEY_PASSWORD`: key password

Never commit the keystore or passwords. Keep a secure backup; losing the key prevents future releases from updating installations signed with it. Debug and Release use different application IDs, so they can be installed side-by-side. Their private app data and encrypted keys are separate and are not migrated automatically. The cloud runner's debug signing key is not a stable release identity; do not rely on successive debug artifacts installing over one another. The first stable Release installation uses the protected keystore; later releases signed with that same key and a higher versionCode can be installed as updates.

## Visual identity

The Android app now uses a dark Material 3 dashboard, compact bottom navigation with a section menu, a custom NOVA launcher mark, and a readable per-provider evidence summary instead of dumping full JSON into every asset card. Settings include the requested `Developed by mozafari` credit.

## Safety and limitations

- NOVA is research / paper-only and does not send live exchange orders.
- Synthetic/demo data is for UI and pipeline testing only.
- A successful build does not prove every external provider is reachable in every region or account tier. Real-device validation is still required.
- Uninstalling the app removes private app state and locally stored keys.


## Earlier 15.9.0 interface direction (superseded by 15.10.0)

The Android Compose interface uses an iOS/iPadOS 27 Liquid Glass-inspired visual language: translucent layered surfaces, softly highlighted edges, ambient gradient lighting, a floating bottom navigation dock, and improved contrast for data-dense research screens. This is a native Android implementation, not Apple's platform UI, and it preserves RTL Persian text and the existing NOVA research modules.
