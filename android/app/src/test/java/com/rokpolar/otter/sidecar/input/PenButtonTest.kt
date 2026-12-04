package com.rokpolar.otter.sidecar.input

import android.view.MotionEvent
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PenButtonTest {
    private val stylus = MotionEvent.TOOL_TYPE_STYLUS

    @Test
    fun sideButtonHeldIsARightClickOnAGestureHost() {
        assertTrue(isPenSecondaryClick(MotionEvent.BUTTON_STYLUS_PRIMARY, stylus, true))
        assertTrue(isPenSecondaryClick(MotionEvent.BUTTON_SECONDARY, stylus, true))
    }

    @Test
    fun plainPenEraserAndOldHostsKeepTheStroke() {
        assertFalse(isPenSecondaryClick(0, stylus, true))
        assertFalse(isPenSecondaryClick(MotionEvent.BUTTON_STYLUS_PRIMARY, stylus, false))
        assertFalse(
            isPenSecondaryClick(MotionEvent.BUTTON_STYLUS_PRIMARY, MotionEvent.TOOL_TYPE_ERASER, true)
        )
        assertFalse(
            isPenSecondaryClick(MotionEvent.BUTTON_STYLUS_SECONDARY, stylus, true)
        )
    }
}
