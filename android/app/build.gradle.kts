plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }
android {
    namespace = "com.szop.chat"
    compileSdk = 34
    defaultConfig {
        applicationId = "com.szop.chat"
        minSdk = 28; targetSdk = 34; versionCode = 1; versionName = "1.0"
        ndk { abiFilters += "arm64-v8a" }
    }
    // Fixed signing key so every build can update-install over the last one (keeps your copied model)
    // If CI provides a private keystore (see README "Signing"), use it. Otherwise fall back to the
    // committed debug key so existing installs still update in place.
    val ksPath = System.getenv("SZOP_KEYSTORE")
    signingConfigs {
        getByName("debug") {
            if (ksPath != null && file(ksPath).exists()) {
                storeFile = file(ksPath)
                storePassword = System.getenv("SZOP_KS_PASS")
                keyAlias = System.getenv("SZOP_KEY_ALIAS")
                keyPassword = System.getenv("SZOP_KEY_PASS")
            } else {
                storeFile = file("debug.keystore")
                storePassword = "android"
                keyAlias = "androiddebugkey"
                keyPassword = "android"
            }
        }
    }
    buildTypes {
        getByName("debug") {
            // Published APKs must not be debuggable (run-as / WebView debugging of private data).
            isDebuggable = false
        }
    }
    // llama-server ships as libllama_server.so and is executed from nativeLibraryDir
    packaging { jniLibs { useLegacyPackaging = true } }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
}
