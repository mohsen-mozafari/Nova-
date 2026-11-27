# NOVA Android — on-device build

NOVA Android embeds the existing Python research/decision core inside the APK using Chaquopy. The user interface is native Android (Jetpack Compose). **The NOVA runtime and its state do not run on a remote server.**

## Device/runtime model

- Python 3.13 and the existing NOVA Python modules are packaged inside the application.
- Processing, decision gates, backtests, local model registry, learning and the journal execute on the phone.
- Persistent state is redirected to the app-private `files/nova_state` directory and survives ordinary app upgrades. Uninstalling the app removes that private data.
- The build targets `arm64-v8a` and `x86_64`, with Android API 24 as the minimum.
- The existing Streamlit/Windows launcher is not shipped in the APK; it is replaced by a native Android screen layer.
- Market prices, news and optional Gemini second opinions still require an internet connection to their respective external providers. This is direct device-to-provider traffic, not a NOVA server. Previously downloaded/cached data and on-device model computations remain local.
- API keys entered on the Settings page are encrypted with an AES-GCM key held by Android Keystore; the plaintext is passed to Python only in memory and is not committed to Git.
- The original paper-only safety boundary is enforced: no live order path is introduced.

## Build

A GitHub Actions workflow at `.github/workflows/android-apk.yml` runs Python regression tests, then builds `android/app/build/outputs/apk/debug/app-debug.apk`. The artifact is signed with the standard debug key and can be installed for testing. A separately signed release APK should be added only when a release keystore and protected GitHub secrets have been configured.

Manual build (JDK 17, Python 3.13, Android SDK, Gradle 8.13):

```bash
cd android
gradle :app:assembleDebug
```

## Feature mapping

The mobile screens use the existing `nova_services.py` APIs and the original core modules:

- Overview / configuration status
- Watchlist analysis for عیار، سیلور، BTC and ETH; optional news, order book and Gemini
- Backtesting with the existing strategies and engine
- Read-only Paper Portfolio state
- Decision journal, manual outcome recording and explicit learning
- Champion model registry
- Read-only provider health checks and secure API-key settings
- Guide and safety information

The Kotlin layer is only an adapter and renderer. It does not calculate scores or create new recommendations. `android/app/src/main/python/android_bridge.py` configures storage/secrets before importing core services.

## Validation status

The source port and build workflow are prepared, but this environment has no Android SDK/Gradle installation and cannot execute a real device build. The first GitHub Actions run is the authoritative Android dependency/build check. In particular, Chaquopy must resolve every dependency from `requirements.txt` for the selected Android ABIs; any package compatibility issue must be corrected based on that build log before calling the APK verified.
