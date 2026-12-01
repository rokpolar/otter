package com.rokpolar.otter.sidecar

import android.content.Context
import android.util.DisplayMetrics

/**
 * User-configurable stream settings, sent to the Mac in the HELLO packet.
 * Changes apply on the next connection.
 */
class AppSettings(context: Context) {
    private val prefs = context.getSharedPreferences("submonitor_settings", Context.MODE_PRIVATE)

    var resolutionPreset: String
        get() = prefs.getString(KEY_RESOLUTION, RES_NATIVE) ?: RES_NATIVE
        set(value) = prefs.edit().putString(KEY_RESOLUTION, value).apply()

    var fps: Int
        get() = prefs.getInt(KEY_FPS, 60)
        set(value) = prefs.edit().putInt(KEY_FPS, value).apply()

    var bitrateMbps: Int
        get() = prefs.getInt(KEY_BITRATE, 18)
        set(value) = prefs.edit().putInt(KEY_BITRATE, value).apply()

    var showStats: Boolean
        get() = prefs.getBoolean(KEY_SHOW_STATS, true)
        set(value) = prefs.edit().putBoolean(KEY_SHOW_STATS, value).apply()

    /** How touches on the tablet are forwarded to the Mac. */
    var touchMode: String
        get() = prefs.getString(KEY_TOUCH_MODE, TOUCH_ALL) ?: TOUCH_ALL
        set(value) = prefs.edit().putString(KEY_TOUCH_MODE, value).apply()

    /** Draw pen strokes locally the moment the stylus touches (hides latency). */
    var inkPreview: Boolean
        get() = prefs.getBoolean(KEY_INK_PREVIEW, true)
        set(value) = prefs.edit().putBoolean(KEY_INK_PREVIEW, value).apply()

    /** Returns the requested virtual display size (landscape width x height). */
    fun resolveResolution(metrics: DisplayMetrics): Pair<Int, Int> {
        // Panel metrics in landscape; swap if the activity was measured in portrait
        val nativeW = maxOf(metrics.widthPixels, metrics.heightPixels)
        val nativeH = minOf(metrics.widthPixels, metrics.heightPixels)
        return when (resolutionPreset) {
            RES_1920 -> 1920 to 1200
            RES_1600 -> 1600 to 1000
            RES_1280 -> 1280 to 800
            else -> nativeW to nativeH
        }
    }

    fun resolutionLabel(metrics: DisplayMetrics): String {
        val (w, h) = resolveResolution(metrics)
        return "$w × $h"
    }

    companion object {
        private const val KEY_RESOLUTION = "resolution"
        private const val KEY_FPS = "fps"
        private const val KEY_BITRATE = "bitrate"
        private const val KEY_SHOW_STATS = "show_stats"
        private const val KEY_TOUCH_MODE = "touch_mode"
        private const val KEY_INK_PREVIEW = "ink_preview"

        const val TOUCH_ALL = "all"
        const val TOUCH_STYLUS = "stylus"
        const val TOUCH_OFF = "off"

        const val RES_NATIVE = "native"
        const val RES_1920 = "1920x1200"
        const val RES_1600 = "1600x1000"
        const val RES_1280 = "1280x800"
    }
}
