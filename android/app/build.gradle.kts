import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Release signing is optional: without android/secrets.properties (git-ignored) or the
// OTTER_RELEASE_* environment variables, the release APK is built unsigned. Otter ships the APK
// through GitHub Releases, so this key is the app's permanent signing key: an APK signed with
// any other key cannot update an installed copy.
val releaseSigning =
    Properties().apply {
        rootProject.file("secrets.properties").takeIf { it.isFile }?.inputStream()?.use(::load)
        mapOf(
                "storeFile" to "OTTER_RELEASE_STORE_FILE",
                "storePassword" to "OTTER_RELEASE_STORE_PASSWORD",
                "keyAlias" to "OTTER_RELEASE_KEY_ALIAS",
                "keyPassword" to "OTTER_RELEASE_KEY_PASSWORD",
            )
            .forEach { (key, env) -> System.getenv(env)?.let { setProperty(key, it) } }
    }
val hasReleaseSigning =
    listOf("storeFile", "storePassword", "keyAlias", "keyPassword").all {
        !releaseSigning.getProperty(it).isNullOrBlank()
    }

// Release builds pass -PrequireReleaseSigning=true so a missing release key fails the build
// instead of silently producing an unsigned APK.
if (providers.gradleProperty("requireReleaseSigning").orNull == "true" && !hasReleaseSigning) {
    throw GradleException(
        "requireReleaseSigning=true but the release key is not configured: set android/secrets.properties " +
            "or OTTER_RELEASE_STORE_FILE, OTTER_RELEASE_STORE_PASSWORD, OTTER_RELEASE_KEY_ALIAS, OTTER_RELEASE_KEY_PASSWORD"
    )
}

android {
    namespace = "com.rokpolar.otter.sidecar"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.rokpolar.otter"
        versionCode = 4
        versionName = "1.2.0"
        targetSdk = 36
        minSdk = 29
    }

    signingConfigs {
        if (hasReleaseSigning) {
            create("release") {
                storeFile = rootProject.file(releaseSigning.getProperty("storeFile"))
                storePassword = releaseSigning.getProperty("storePassword")
                keyAlias = releaseSigning.getProperty("keyAlias")
                keyPassword = releaseSigning.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            if (hasReleaseSigning) signingConfig = signingConfigs.getByName("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    testOptions {
        // Lets JVM tests drive SessionController: android.util.Log and friends return defaults.
        unitTests.isReturnDefaultValues = true
        unitTests.all {
            val vectors = rootProject.file("../protocol/vectors/v1.json")
            it.inputs.file(vectors)
            it.systemProperty("otter.vectors", vectors.path)
            val wifiVectors = rootProject.file("../protocol/vectors/wifi_v1.json")
            it.inputs.file(wifiVectors)
            it.systemProperty("otter.wifiVectors", wifiVectors.path)
            // Opt-in interop checks: OTTER_WIFI_INTEROP=1 (Python host spike) and
            // OTTER_WIFI_MAC_HOST=<Swift test binary running WifiJvmInteropTests> (real Mac listener).
            it.environment("OTTER_WIFI_INTEROP", System.getenv("OTTER_WIFI_INTEROP") ?: "")
            it.environment("OTTER_WIFI_MAC_HOST", System.getenv("OTTER_WIFI_MAC_HOST") ?: "")
        }
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
    // android.jar's org.json is a stub in JVM unit tests; this is the real implementation.
    testImplementation("org.json:json:20260814")
    implementation("androidx.core:core-ktx:1.18.0")
    implementation("androidx.appcompat:appcompat:1.8.0")
    implementation("com.google.android.material:material:1.14.0")
    implementation("androidx.input:input-motionprediction:1.0.1")
    // QR pairing without Google Play services: ZXing's decoder and its camera screen (Apache-2.0).
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
    implementation("com.google.zxing:core:3.5.4")
}
