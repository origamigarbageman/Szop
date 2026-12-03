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
    signingConfigs {
        getByName("debug") {
            storeFile = file("debug.keystore")
            storePassword = "android"
            keyAlias = "androiddebugkey"
            keyPassword = "android"
        }
    }
    // llama-server ships as libllama_server.so and is executed from nativeLibraryDir
    packaging { jniLibs { useLegacyPackaging = true } }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
}
