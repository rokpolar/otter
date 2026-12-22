package com.rokpolar.otter.sidecar.settings

import java.io.File
import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Test

class AppLanguageTest {
    @Test
    fun offersTheSystemFirstThenEveryLanguageInItsOwnName() {
        assertEquals(
            listOf(
                "" to "System default",
                "en" to "English",
                "ko" to "한국어",
                "ja" to "日本語",
                "zh-Hans" to "简体中文",
                "zh-Hant" to "繁體中文",
                "es" to "Español",
                "fr" to "Français",
                "de" to "Deutsch",
                "pt-BR" to "Português (Brasil)",
                "ru" to "Русский",
            ),
            AppLanguage.options("System default"),
        )
    }

    @Test
    fun everyOptionReadsBackAsItself() {
        for ((tag, _) in AppLanguage.options("System default")) {
            assertEquals(tag, AppLanguage.normalize(tag))
            // As Android hands it back: through a Locale.
            if (tag.isNotEmpty()) {
                assertEquals(tag, AppLanguage.normalize(Locale.forLanguageTag(tag).toLanguageTag()))
            }
        }
    }

    @Test
    fun chineseGoesByScriptThenRegion() {
        for (tag in listOf("zh", "zh-CN", "zh-SG", "zh-Hans", "zh-Hans-CN", "zh-Hans-HK", "zh_CN")) {
            assertEquals(tag, "zh-Hans", AppLanguage.normalize(tag))
        }
        for (tag in listOf("zh-TW", "zh-HK", "zh-MO", "zh-Hant", "zh-Hant-TW", "zh-Hant-CN", "ZH-hant")) {
            assertEquals(tag, "zh-Hant", AppLanguage.normalize(tag))
        }
    }

    @Test
    fun otherLanguagesIgnoreTheRegion() {
        val expected =
            mapOf(
                "en-US" to "en",
                "ko-KR" to "ko",
                "ja-JP" to "ja",
                "es-419" to "es",
                "fr-CA" to "fr",
                "de-AT" to "de",
                "pt" to "pt-BR",
                "pt-BR" to "pt-BR",
                "pt-PT" to "pt-BR",
                "ru-RU" to "ru",
            )
        for ((tag, option) in expected) assertEquals(tag, option, AppLanguage.normalize(tag))
    }

    @Test
    fun nothingOrAnUnknownLanguageFollowsTheSystem() {
        // "est" and "kok" only start like languages Otter has.
        for (tag in listOf(null, "", "und", "it-IT", "est", "kok-IN")) {
            assertEquals(tag, AppLanguage.SYSTEM, AppLanguage.normalize(tag))
        }
    }

    @Test
    fun systemSettingsListTheSameLanguages() {
        val config = File("src/main/res/xml/locales_config.xml").readText()
        val listed = Regex("<locale android:name=\"([^\"]+)\"").findAll(config).map { it.groupValues[1] }.toList()
        assertEquals(AppLanguage.entries.map { it.tag }, listed)
    }
}
