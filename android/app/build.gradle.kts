import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Release signing is optional: without android/secrets.properties (git-ignored) or the
// OTTER_UPLOAD_* environment variables, release APKs and AABs are built unsigned.
val releaseSigning =
    Properties().apply {
        rootProject.file("secrets.properties").takeIf { it.isFile }?.inputStream()?.use(::load)
        mapOf(
                "storeFile" to "OTTER_UPLOAD_STORE_FILE",
                "storePassword" to "OTTER_UPLOAD_STORE_PASSWORD",
                "keyAlias" to "OTTER_UPLOAD_KEY_ALIAS",
                "keyPassword" to "OTTER_UPLOAD_KEY_PASSWORD",
            )
            .forEach { (key, env) -> System.getenv(env)?.let { setProperty(key, it) } }
    }
val hasReleaseSigning =
    listOf("storeFile", "storePassword", "keyAlias", "keyPassword").all {
        !releaseSigning.getProperty(it).isNullOrBlank()
    }

// Release builds pass -PrequireReleaseSigning=true so a missing upload key fails the build
// instead of silently producing an unsigned bundle.
if (providers.gradleProperty("requireReleaseSigning").orNull == "true" && !hasReleaseSigning) {
    throw GradleException(
        "requireReleaseSigning=true but the upload key is not configured: set android/secrets.properties " +
            "or OTTER_UPLOAD_STORE_FILE, OTTER_UPLOAD_STORE_PASSWORD, OTTER_UPLOAD_KEY_ALIAS, OTTER_UPLOAD_KEY_PASSWORD"
    )
}

android {
    namespace = "com.rokpolar.otter.sidecar"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.rokpolar.otter"
        versionCode = 2
        versionName = "1.1.0"
        targetSdk = 36
        minSdk = 29
    }

    signingConfigs {
        if (hasReleaseSigning) {
            create("upload") {
                storeFile = rootProject.file(releaseSigning.getProperty("storeFile"))
                storePassword = releaseSigning.getProperty("storePassword")
                keyAlias = releaseSigning.getProperty("keyAlias")
                keyPassword = releaseSigning.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            if (hasReleaseSigning) signingConfig = signingConfigs.getByName("upload")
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
        unitTests.all {
            val vectors = rootProject.file("../protocol/vectors/v1.json")
            it.inputs.file(vectors)
            it.systemProperty("otter.vectors", vectors.path)
        }
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
    // android.jar's org.json is a stub in JVM unit tests; this is the real implementation.
    testImplementation("org.json:json:20240303")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
    implementation("androidx.input:input-motionprediction:1.0.0")
}
