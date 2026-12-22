package com.rokpolar.otter.sidecar.settings

import com.rokpolar.otter.sidecar.protocol.HostOs
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AppSettingsTest {
    /** Exactly the keys a 1.2.0 install wrote: no transport or Wi-Fi keys at all. */
    private fun legacyInstall() =
        MapSettingsStore(
            "resolution" to "1600x1000",
            "fps" to 120,
            "bitrate" to 40,
            "show_stats" to false,
            "touch_mode" to "stylus",
            "ink_preview" to false,
            "last_host_caps" to "0100010f000000",
        )

    @Test
    fun legacySettingsLoadWithUsbDefaults() {
        val settings = AppSettings(legacyInstall())
        assertEquals(VideoProfile(ResolutionPreset.P1600, 120, 40), settings.usbProfile)
        assertEquals(AppSettings.WIFI_DEFAULT_PROFILE, settings.wifiProfile)
        assertFalse(settings.wifiAutoConnect)
        assertFalse(settings.showStats)
        assertEquals(TouchMode.STYLUS, settings.touchMode)
        assertEquals(HostOs.MACOS, settings.lastHost?.os)
    }

    @Test
    fun freshInstallDefaults() {
        val settings = AppSettings(MapSettingsStore())
        assertEquals(VideoProfile(ResolutionPreset.NATIVE, 60, 18), settings.usbProfile)
        assertEquals(VideoProfile(ResolutionPreset.P1920, 30, 8), settings.wifiProfile)
        assertFalse(settings.wifiAutoConnect)
        assertFalse(settings.showStats)
    }

    @Test
    fun connectionDetailsKeepWhatTheUserChose() {
        // Turned on in an older version, where that was also the default.
        val store = MapSettingsStore("show_stats" to true)
        val settings = AppSettings(store)
        assertTrue(settings.showStats)
        settings.showStats = false
        assertFalse(AppSettings(store).showStats)
        settings.showStats = true
        assertTrue(AppSettings(store).showStats)
    }

    @Test
    fun unknownStoredValuesFallBackToSafeDefaults() {
        val settings = AppSettings(MapSettingsStore("wifi_resolution" to "8k"))
        assertEquals(ResolutionPreset.P1920, settings.wifiResolutionPreset)
    }

    @Test
    fun wifiProfileIsStoredSeparatelyFromUsb() {
        val store = legacyInstall()
        val settings = AppSettings(store)
        settings.wifiFps = 60
        settings.wifiBitrateMbps = 12
        settings.wifiResolutionPreset = ResolutionPreset.P1280
        settings.wifiAutoConnect = true
        assertEquals(VideoProfile(ResolutionPreset.P1600, 120, 40), settings.usbProfile)
        assertEquals(VideoProfile(ResolutionPreset.P1280, 60, 12), settings.wifiProfile)
        val reloaded = AppSettings(store)
        assertTrue(reloaded.wifiAutoConnect)
    }
}
