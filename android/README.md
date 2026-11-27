# NOVA Android — on-device build

NOVA Android embeds the existing Python research/decision core inside the APK using Chaquopy. The user interface is native Android (Jetpack Compose). **The NOVA runtime and its state do not run on a remote server.**

## Device/runtime model

- Python 3.12 and the existing NOVA Python modules are packaged inside the application.
- Processing, decision gates, backtests, local model registry, learning and the journal execute on the phone.
- Persistent state is redirected to the app-private `files/nova_state` directory and survives ordinary app upgrades. Uninstalling the app removes that private data.
- The build targets `arm64-v8a` and `x86_64`, with Android API 24 as the minimum.
- The existing Streamlit/Windows launcher is not shipped in the APK; it is replaced by a native Android screen layer.
- Market prices, news and optional Gemini second opinions still require an internet connection to their respective external providers. This is direct device-to-provider traffic, not a NOVA server. Previously downloaded/cached data and on-device model computations remain local.
- API keys entered on the Settings page are encrypted with an AES-GCM key held by Android Keystore; the plaintext is passed to Python only in memory and is not committed to Git.
- The original paper-only safety boundary is enforced: no live order path is introduced.

## Build

The GitHub Actions workflow at `.github/workflows/bootstrap-android.yml` extracts the source archive, runs Python checks and builds `android/app/build/outputs/apk/debug/app-debug.apk`. The artifact is signed with the standard debug key and is intended for installation/testing. A separately signed release APK requires a release keystore and protected GitHub secrets.

Manual build (JDK 17, Python 3.12, Android SDK, Gradle 8.13):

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

A successful source-level test or synthetic bridge test is not proof of a working APK. The authoritative build result is the GitHub Actions run. A successful source-level test or synthetic bridge test is not proof of a working APK. The authoritative build result is the GitHub Actions run. The Android dependency configuration pins Pandas 2.1.3, the available Python 3.12 Android wheel. Android TSETMC history uses `nova_tse_adapter.py`, which implements the `Ticker.history` data-frame contract consumed by the mobile `data_fetcher.py` over TSETMC's public HTTPS API; the desktop retains upstream `pytse-client` in the root `requirements.txt`. Android Gemini uses `gemini_rest_adapter.py` with the GenerateContent HTTPS API and Google Search grounding, avoiding the SDK's unavailable Android `pydantic-core` wheel; the desktop retains the official `google-genai` SDK in the root requirements. The mobile API key is sent in the `x-goog-api-key` header and is not written to the Python files. Unit tests use synthetic API responses only. The APK must still pass Gradle packaging and on-device checks before being called verified.
