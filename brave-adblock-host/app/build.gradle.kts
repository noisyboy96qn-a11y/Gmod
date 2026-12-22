plugins {
    id("com.android.application")
}

android {
    namespace = "com.ltdat.ytcar.adblockpayload"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.ltdat.ytcar.adblockpayload"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_21
        targetCompatibility = JavaVersion.VERSION_21
    }

    packaging {
        jniLibs {
            useLegacyPackaging = false
        }
    }
}

dependencies {
    implementation(files("libs/adblock-classes.jar"))
    // Required at runtime by the upstream Kotlin wrapper; Java source avoids
    // compiling against the wrapper's newer Kotlin metadata.
    implementation("org.jetbrains.kotlin:kotlin-stdlib:2.4.10")
}
