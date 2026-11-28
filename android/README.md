# NOVA Android 15.9.0 — on-device build

NOVA embeds the Python research core inside the APK using Chaquopy. The UI is native Jetpack Compose. Calculations and local state run on the phone; no NOVA server is required.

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


## 15.9.0 interface refresh

The Android Compose interface uses an iOS/iPadOS 27 Liquid Glass-inspired visual language: translucent layered surfaces, softly highlighted edges, ambient gradient lighting, a floating bottom navigation dock, and improved contrast for data-dense research screens. This is a native Android implementation, not Apple's platform UI, and it preserves RTL Persian text and the existing NOVA research modules.
