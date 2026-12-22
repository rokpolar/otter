package com.rokpolar.otter.sidecar.settings

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** HELLO carries the size in the orientation the device is held in when the host connects. */
class HelloSizeTest {
    @Test
    fun nativeFollowsTheScreenOrientation() {
        assertEquals(3200 to 2000, AppSettings.helloSize(ResolutionPreset.NATIVE, 3200, 2000))
        assertEquals(1080 to 2400, AppSettings.helloSize(ResolutionPreset.NATIVE, 1080, 2400))
    }

    @Test
    fun presetsTurnWithAPortraitScreen() {
        assertEquals(1920 to 1200, AppSettings.helloSize(ResolutionPreset.P1920, 3200, 2000))
        assertEquals(1200 to 1920, AppSettings.helloSize(ResolutionPreset.P1920, 2000, 3200))
        assertEquals(800 to 1280, AppSettings.helloSize(ResolutionPreset.P1280, 1080, 2400))
    }

    @Test
    fun fit2560KeepsTheScreenRatioAndNeverScalesUp() {
        fun size(width: Int, height: Int) = AppSettings.helloSize(ResolutionPreset.FIT2560, width, height)
        assertEquals(2560 to 1600, size(3200, 2000))
        assertEquals(1600 to 2560, size(2000, 3200))
        assertEquals(2560 to 1598, size(2960, 1848)) // the size the computers' own fit2560 gives
        assertEquals(2560 to 1440, size(2560, 1440))
        assertEquals(1080 to 2400, size(1080, 2400))
    }

    @Test
    fun onlyASmallerPictureOnBothSidesIsTheComputersSetting() {
        val asked = 3200 to 2000
        assertTrue(AppSettings.reducedByComputer(asked, 1920 to 1200))
        assertFalse(AppSettings.reducedByComputer(asked, 3200 to 2000))
        assertFalse(AppSettings.reducedByComputer(1591 to 1851, 1590 to 1850)) // rounded to even
        assertFalse(AppSettings.reducedByComputer(asked, 3200 to 1800)) // mirrors a 16:9 screen
        assertFalse(AppSettings.reducedByComputer(1280 to 800, 1920 to 1200))
    }

    @Test
    fun unknownKeysFallBackToDefaults() {
        assertEquals(ResolutionPreset.NATIVE, ResolutionPreset.fromKey("unknown"))
        assertEquals(TouchMode.ALL, TouchMode.fromKey("unknown"))
        assertEquals(TouchMode.STYLUS, TouchMode.fromKey("stylus"))
    }
}
