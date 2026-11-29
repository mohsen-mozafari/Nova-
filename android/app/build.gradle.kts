plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
}

val releaseStorePath = System.getenv("NOVA_RELEASE_STORE_FILE")
val releaseStorePassword = System.getenv("NOVA_RELEASE_STORE_PASSWORD")
val releaseKeyAlias = System.getenv("NOVA_RELEASE_KEY_ALIAS")
val releaseKeyPassword = System.getenv("NOVA_RELEASE_KEY_PASSWORD")
val hasStableSigning = listOf(releaseStorePath, releaseStorePassword, releaseKeyAlias, releaseKeyPassword).all { !it.isNullOrBlank() }

android {
    namespace = "com.mohsen.nova"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.mohsen.nova"
        minSdk = 24
        targetSdk = 36
        versionCode = 188
        versionName = "15.14.7"
        ndk {
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    signingConfigs {
        create("release") {
            if (hasStableSigning) {
                storeFile = file(releaseStorePath!!)
                storePassword = releaseStorePassword
                keyAlias = releaseKeyAlias
                keyPassword = releaseKeyPassword
            }
        }
    }

    buildTypes {
        debug {
            applicationIdSuffix = ".debug"
            versionNameSuffix = "-debug"
            // Sign the existing bootstrap/debug package with the permanent key
            // after the one-time migration to the new certificate.
            if (hasStableSigning) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
        release {
            if (hasStableSigning) {
                signingConfig = signingConfigs.getByName("release")
            }
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        compose = true
    }
}

chaquopy {
    defaultConfig {
        buildPython("python3.12")
        version = "3.12"
        pip {
            install("numpy>=1.24")
            // Chaquopy currently publishes Python 3.12 Android wheels for pandas 2.1.3.
            install("pandas==2.1.3")
            install("joblib>=1.3")
            install("requests>=2.31")
            install("yfinance>=0.2.40")
            // Android fetch_crypto uses the Binance public REST endpoint; desktop retains CCXT.
            // Android uses nova_tse_adapter.py for TSETMC daily history.
            // The upstream pytse-client dependency remains in the desktop requirements only.
            install("tenacity>=8.0")
            install("jdatetime>=4.0")
            install("vaderSentiment>=3.3")
            install("python-dateutil>=2.8")
            install("websocket-client>=1.8")
        }
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2025.08.00"))
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.9.2")
    implementation("androidx.work:work-runtime-ktx:2.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    implementation("io.coil-kt:coil-compose:2.7.0")
    debugImplementation("androidx.compose.ui:ui-tooling")
}
