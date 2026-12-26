import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

// Imzo kaliti ombordan tashqarida turadi (ombor ochiq). U yo'qolsa ilovani yangilab bo'lmaydi.
val kalitFayl = file("D:/android/kalitlar/xozmag_sms.properties")
val kalit = Properties().apply { if (kalitFayl.exists()) kalitFayl.inputStream().use { load(it) } }

val versiya = rootProject.file("versiya.txt").readText().trim()
val (katta, orta, kichik) = versiya.split(".").map(String::toInt)

// C: da joy kam
layout.buildDirectory.set(file("D:/android/build/xozmag_sms"))

android {
    namespace = "uz.xozmag.sms"
    compileSdk = 35

    defaultConfig {
        minSdk = 26
        targetSdk = 35
        versionCode = katta * 10000 + orta * 100 + kichik
        versionName = versiya
        buildConfigField("String", "VERSIYA", "\"$versiya\"")
        buildConfigField("boolean", "SINOV", "false")
    }
    // Bitta manbadan ikki do'kon ilovasi. applicationId o'zgarmasin: o'zgarsa telefondagisi yangilanmaydi
    flavorDimensions += "dokon"
    productFlavors {
        fun dokon(nom: String, paket: String, sayt: String, yozuv: String, agent: String) = create(nom) {
            dimension = "dokon"
            applicationId = paket
            resValue("string", "nomi", yozuv)
            buildConfigField("String", "NOMI", "\"$yozuv\"")
            buildConfigField("String", "AGENT", "\"$agent\"")     // saytdagi config/brend.py: SMS_ILOVA
            buildConfigField("String", "SAYT", "\"$sayt\"")
        }
        dokon("xozmag", "uz.xozmag.sms", "https://xozmag.pythonanywhere.com", "BizaroPOS Xozmag", "XozmagSms")
        dokon("aeq", "uz.aeq.sms", "https://mrclaydsmasterpiece.pythonanywhere.com", "BizaroPOS AEQ", "AEQSms")
    }
    signingConfigs {
        if (kalitFayl.exists()) create("chiqarish") {
            storeFile = file(kalit.getProperty("storeFile"))
            storePassword = kalit.getProperty("storePassword")
            keyAlias = kalit.getProperty("keyAlias")
            keyPassword = kalit.getProperty("keyPassword")
        }
    }
    buildTypes {
        // Telefonda sinash uchun alohida nusxa: kompyuterdagi sinov_server.py ga (adb reverse) ulanadi
        debug {
            applicationIdSuffix = ".sinov"
            buildConfigField("String", "SAYT", "\"http://127.0.0.1:8123\"")
            buildConfigField("boolean", "SINOV", "true")
        }
        release {
            isMinifyEnabled = false
            // Kalitsiz yig'ilgan APK eskisining ustiga o'rnatilmaydi — debug kalitiga jimgina o'tmaymiz
            if (kalitFayl.exists()) signingConfig = signingConfigs.getByName("chiqarish")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { compose = true; buildConfig = true }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.work:work-runtime-ktx:2.9.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
    implementation("androidx.concurrent:concurrent-futures-ktx:1.1.0")
    implementation(platform("androidx.compose:compose-bom:2024.10.01"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
