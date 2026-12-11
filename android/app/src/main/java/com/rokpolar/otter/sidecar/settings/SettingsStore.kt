package com.rokpolar.otter.sidecar.settings

import android.content.SharedPreferences
import androidx.core.content.edit

/** Key-value storage behind [AppSettings], so the settings logic runs in JVM unit tests. */
interface SettingsStore {
    fun getString(key: String, default: String?): String?

    fun getInt(key: String, default: Int): Int

    fun getBoolean(key: String, default: Boolean): Boolean

    fun edit(block: Editor.() -> Unit)

    interface Editor {
        fun putString(key: String, value: String)

        fun putInt(key: String, value: Int)

        fun putBoolean(key: String, value: Boolean)

        fun remove(key: String)
    }
}

class SharedPreferencesStore(private val prefs: SharedPreferences) : SettingsStore {
    override fun getString(key: String, default: String?) = prefs.getString(key, default)

    override fun getInt(key: String, default: Int) = prefs.getInt(key, default)

    override fun getBoolean(key: String, default: Boolean) = prefs.getBoolean(key, default)

    override fun edit(block: SettingsStore.Editor.() -> Unit) =
        prefs.edit {
            val editor = this
            object : SettingsStore.Editor {
                    override fun putString(key: String, value: String) {
                        editor.putString(key, value)
                    }

                    override fun putInt(key: String, value: Int) {
                        editor.putInt(key, value)
                    }

                    override fun putBoolean(key: String, value: Boolean) {
                        editor.putBoolean(key, value)
                    }

                    override fun remove(key: String) {
                        editor.remove(key)
                    }
                }
                .block()
        }
}
