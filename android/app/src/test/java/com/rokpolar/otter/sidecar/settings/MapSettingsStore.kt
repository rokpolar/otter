package com.rokpolar.otter.sidecar.settings

/** In-memory [SettingsStore] for JVM tests; [values] mirrors what SharedPreferences would hold. */
class MapSettingsStore(vararg initial: Pair<String, Any>) : SettingsStore {
    val values = mutableMapOf(*initial)

    override fun getString(key: String, default: String?) = values[key] as? String ?: default

    override fun getInt(key: String, default: Int) = values[key] as? Int ?: default

    override fun getBoolean(key: String, default: Boolean) = values[key] as? Boolean ?: default

    override fun edit(block: SettingsStore.Editor.() -> Unit) {
        object : SettingsStore.Editor {
                override fun putString(key: String, value: String) {
                    values[key] = value
                }

                override fun putInt(key: String, value: Int) {
                    values[key] = value
                }

                override fun putBoolean(key: String, value: Boolean) {
                    values[key] = value
                }

                override fun remove(key: String) {
                    values.remove(key)
                }
            }
            .block()
    }
}
