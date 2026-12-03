package com.rokpolar.otter.sidecar.settings

import android.content.Context
import android.util.DisplayMetrics
import androidx.core.content.edit
import com.rokpolar.otter.sidecar.protocol.HostCaps
import com.rokpolar.otter.sidecar.protocol.HostOs

enum class ResolutionPreset(val key: String, val landscapeSize: Pair<Int, Int>?) {
    NATIVE("native", null),
    P1920("1920x1200", 1920 to 1200),
    P1600("1600x1000", 1600 to 1000),
    P1280("1280x800", 1280 to 800);

    /** Presets are landscape sizes; a screen held in portrait gets them turned. */
    fun resolve(screenWidth: Int, screenHeight: Int): Pair<Int, Int> {
        val landscape = landscapeSize ?: return screenWidth to screenHeight
        return if (screenHeight > screenWidth) landscape.second to landscape.first else landscape
    }

    companion object {
        fun fromKey(key: String?): ResolutionPreset =
            entries.firstOrNull { it.key == key } ?: NATIVE
    }
}

enum class TouchMode(val key: String) {
    ALL("all"),
    STYLUS("stylus"),
    OFF("off");

    companion object {
        fun fromKey(key: String?): TouchMode = entries.firstOrNull { it.key == key } ?: ALL
    }
}

/**
 * User-configurable stream settings, sent to the host in the HELLO packet.
 * Changes apply on the next connection.
 */
class AppSettings(context: Context) {
    // Keep legacy SharedPreferences file name so installed upgrades retain user preferences.
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    var resolutionPreset: ResolutionPreset
        get() = ResolutionPreset.fromKey(prefs.getString(KEY_RESOLUTION, ResolutionPreset.NATIVE.key))
        set(value) = prefs.edit { putString(KEY_RESOLUTION, value.key) }

    var fps: Int
        get() = prefs.getInt(KEY_FPS, 60)
        set(value) = prefs.edit { putInt(KEY_FPS, value) }

    var bitrateMbps: Int
        get() = prefs.getInt(KEY_BITRATE, 18)
        set(value) = prefs.edit { putInt(KEY_BITRATE, value) }

    var showStats: Boolean
        get() = prefs.getBoolean(KEY_SHOW_STATS, true)
        set(value) = prefs.edit { putBoolean(KEY_SHOW_STATS, value) }

    /** How touches on the tablet are forwarded to the host. */
    var touchMode: TouchMode
        get() = TouchMode.fromKey(prefs.getString(KEY_TOUCH_MODE, TouchMode.ALL.key))
        set(value) = prefs.edit { putString(KEY_TOUCH_MODE, value.key) }

    /** Draw pen strokes locally the moment the stylus touches (hides latency). */
    var inkPreview: Boolean
        get() = prefs.getBoolean(KEY_INK_PREVIEW, true)
        set(value) = prefs.edit { putBoolean(KEY_INK_PREVIEW, value) }

    /** What the most recently connected computer supported, shown on home and settings screens. */
    var lastHost: HostCaps?
        get() {
            // Stored as the CAPS body, so every capability survives, including ones added later.
            prefs.getString(KEY_LAST_HOST_CAPS, null)?.let { hex ->
                val body = hex.chunked(2).mapNotNull { it.toIntOrNull(16)?.toByte() }.toByteArray()
                return HostCaps.parse(body, 0, body.size)
            }
            // Saved by older versions, which did not record gestures.
            val os = prefs.getString(KEY_LAST_HOST_OS, null) ?: return null
            return HostCaps(
                HostOs.entries.firstOrNull { it.name == os } ?: HostOs.UNKNOWN,
                prefs.getBoolean(KEY_LAST_HOST_EXTENDED, false),
                prefs.getBoolean(KEY_LAST_HOST_INPUT, false),
                prefs.getBoolean(KEY_LAST_HOST_PRESSURE, false),
                prefs.getBoolean(KEY_LAST_HOST_TILT, false),
            )
        }
        set(value) =
            prefs.edit {
                remove(KEY_LAST_HOST_OS)
                if (value == null) {
                    remove(KEY_LAST_HOST_CAPS)
                } else {
                    putString(KEY_LAST_HOST_CAPS, value.body().joinToString("") { "%02x".format(it) })
                }
            }

    /** The display size to ask for, in the screen's current orientation (portrait when upright). */
    fun resolveResolution(metrics: DisplayMetrics): Pair<Int, Int> =
        resolutionPreset.resolve(metrics.widthPixels, metrics.heightPixels)

    fun resolutionLabel(metrics: DisplayMetrics): String {
        val (w, h) = resolveResolution(metrics)
        return "$w × $h"
    }

    companion object {
        private const val PREFS_NAME = "submonitor_settings"
        private const val KEY_RESOLUTION = "resolution"
        private const val KEY_FPS = "fps"
        private const val KEY_BITRATE = "bitrate"
        private const val KEY_SHOW_STATS = "show_stats"
        private const val KEY_TOUCH_MODE = "touch_mode"
        private const val KEY_INK_PREVIEW = "ink_preview"
        private const val KEY_LAST_HOST_CAPS = "last_host_caps"
        private const val KEY_LAST_HOST_OS = "last_host_os"
        private const val KEY_LAST_HOST_EXTENDED = "last_host_extended"
        private const val KEY_LAST_HOST_INPUT = "last_host_input"
        private const val KEY_LAST_HOST_PRESSURE = "last_host_pressure"
        private const val KEY_LAST_HOST_TILT = "last_host_tilt"

        fun helloSize(preset: ResolutionPreset, screenWidth: Int, screenHeight: Int): Pair<Int, Int> =
            preset.resolve(screenWidth, screenHeight)
    }
}
