plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
}

android {
    namespace = "com.mohsen.nova"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.mohsen.nova"
        minSdk = 24
        targetSdk = 36
        versionCode = 155
        versionName = "15.5.0"
        ndk {
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    buildTypes {
        debug {
            applicationIdSuffix = ".debug"
            versionNameSuffix = "-debug"
        }
        release {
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
            // Pin the synchronous CCXT client to an Android-compatible dependency set.
            install("ccxt==4.4.100")
            // Chaquopy has cp312 Android wheels for both configured ABIs.
            install("cryptography==42.0.8")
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
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    debugImplementation("androidx.compose.ui:ui-tooling")
}
