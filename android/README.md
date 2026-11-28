# NOVA Android 15.6.0 — on-device build

NOVA embeds the Python research core inside the APK using Chaquopy. The UI is native Jetpack Compose. Calculations and local state run on the phone; no NOVA server is required.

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

The main CI workflow is `.github/workflows/bootstrap-android.yml`. It runs Python regression tests and builds the debug APK for `arm64-v8a` and `x86_64`.

## Stable signed updates

The tag workflow `.github/workflows/android-release.yml` publishes a signed APK on tags such as `v15.6.0`. A stable signing keystore must be created once and stored only as GitHub Actions repository secrets:

- `NOVA_ANDROID_KEYSTORE_BASE64`: base64-encoded keystore file
- `NOVA_ANDROID_KEYSTORE_PASSWORD`: keystore password
- `NOVA_ANDROID_KEY_ALIAS`: key alias
- `NOVA_ANDROID_KEY_PASSWORD`: key password

Never commit the keystore or passwords. Keep a secure backup; losing the key prevents future releases from updating installations signed with it. Debug and Release use different application IDs, so they can be installed side-by-side. Their private app data is separate and is not migrated automatically. Removing the Debug app later deletes its local data. After the first stable Release installation, later releases signed with the same key can be installed as updates.

## Safety and limitations

- NOVA is research / paper-only and does not send live exchange orders.
- Synthetic/demo data is for UI and pipeline testing only.
- A successful build does not prove every external provider is reachable in every region or account tier. Real-device validation is still required.
- Uninstalling the app removes private app state and locally stored keys.
