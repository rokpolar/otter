package com.rokpolar.otter.sidecar.settings

import androidx.appcompat.app.AppCompatDelegate
import androidx.core.os.LocaleListCompat

/**
 * The languages Otter is translated into, each named in itself so anyone can find their own.
 * AndroidX (Android 13+: the system) keeps the choice, so it isn't in [AppSettings].
 */
enum class AppLanguage(val tag: String, val nativeName: String) {
    ENGLISH("en", "English"),
    KOREAN("ko", "한국어"),
    JAPANESE("ja", "日本語"),
    CHINESE_SIMPLIFIED("zh-Hans", "简体中文"),
    CHINESE_TRADITIONAL("zh-Hant", "繁體中文"),
    SPANISH("es", "Español"),
    FRENCH("fr", "Français"),
    GERMAN("de", "Deutsch"),
    PORTUGUESE("pt-BR", "Português (Brasil)"),
    RUSSIAN("ru", "Русский");

    companion object {
        /** The tag for following the system's language. */
        const val SYSTEM = ""

        /** Every choice as its tag and name, following the system first. */
        fun options(systemName: String): List<Pair<String, String>> =
            listOf(SYSTEM to systemName) + entries.map { it.tag to it.nativeName }

        /** The option a locale belongs to, whatever region it names; [SYSTEM] when there is none. */
        fun normalize(tag: String?): String {
            val parts = tag.orEmpty().replace('_', '-').lowercase().split('-')
            val language =
                when (parts.first()) {
                    "zh" -> if (isTraditional(parts.drop(1))) CHINESE_TRADITIONAL else CHINESE_SIMPLIFIED
                    else -> entries.firstOrNull { it.tag.substringBefore('-') == parts.first() }
                }
            return language?.tag ?: SYSTEM
        }

        /** A script decides before the region: zh-Hans-HK is Simplified. */
        private fun isTraditional(subtags: List<String>): Boolean =
            "hant" in subtags || ("hans" !in subtags && subtags.any { it in setOf("tw", "hk", "mo") })

        /** The tag in use now. */
        fun current(): String = normalize(AppCompatDelegate.getApplicationLocales()[0]?.toLanguageTag())

        /** Switches the app at once: AppCompat recreates every open activity. */
        fun use(tag: String) {
            AppCompatDelegate.setApplicationLocales(
                if (tag == SYSTEM) LocaleListCompat.getEmptyLocaleList()
                else LocaleListCompat.forLanguageTags(tag)
            )
        }
    }
}
