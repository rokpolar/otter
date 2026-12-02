package com.rokpolar.otter.sidecar

import org.junit.Assert.assertEquals
import org.junit.Test

/** HELLO carries the size in the orientation the device is held in when the host connects. */
class HelloSizeTest {
    @Test
    fun nativeFollowsTheScreenOrientation() {
        assertEquals(3200 to 2000, AppSettings.helloSize(AppSettings.RES_NATIVE, 3200, 2000))
        assertEquals(1080 to 2400, AppSettings.helloSize(AppSettings.RES_NATIVE, 1080, 2400))
    }

    @Test
    fun presetsTurnWithAPortraitScreen() {
        assertEquals(1920 to 1200, AppSettings.helloSize(AppSettings.RES_1920, 3200, 2000))
        assertEquals(1200 to 1920, AppSettings.helloSize(AppSettings.RES_1920, 2000, 3200))
        assertEquals(800 to 1280, AppSettings.helloSize(AppSettings.RES_1280, 1080, 2400))
    }
}
