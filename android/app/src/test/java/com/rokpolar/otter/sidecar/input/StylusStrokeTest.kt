package com.rokpolar.otter.sidecar.input

import android.view.MotionEvent.ACTION_CANCEL
import android.view.MotionEvent.ACTION_DOWN
import android.view.MotionEvent.ACTION_MOVE
import android.view.MotionEvent.ACTION_POINTER_DOWN
import android.view.MotionEvent.ACTION_POINTER_UP
import android.view.MotionEvent.ACTION_UP
import android.view.MotionEvent.TOOL_TYPE_ERASER
import android.view.MotionEvent.TOOL_TYPE_FINGER
import android.view.MotionEvent.TOOL_TYPE_STYLUS
import com.rokpolar.otter.sidecar.protocol.TouchAction
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class StylusStrokeTest {
    @Test
    fun palmFirstAndReorderedPointersStillUseThePen() {
        val stroke = StylusStroke()
        assertNull(stroke.update(ACTION_DOWN, 4, TOOL_TYPE_FINGER))
        assertEquals(TouchAction.DOWN, stroke.update(ACTION_POINTER_DOWN, 9, TOOL_TYPE_STYLUS))
        assertEquals(TouchAction.MOVE, stroke.update(ACTION_MOVE, 4, TOOL_TYPE_FINGER))
        assertEquals(9, stroke.pointerId)
        assertNull(stroke.update(ACTION_POINTER_UP, 4, TOOL_TYPE_FINGER))
        assertEquals(TouchAction.UP, stroke.update(ACTION_UP, 9, TOOL_TYPE_STYLUS))
    }

    @Test
    fun liftingTheEraserOrCancellingSuppressesTheRemainingPalm() {
        val stroke = StylusStroke()
        for (end in listOf(ACTION_POINTER_UP, ACTION_CANCEL)) {
            assertEquals(TouchAction.DOWN, stroke.update(ACTION_DOWN, 7, TOOL_TYPE_ERASER))
            assertNull(stroke.update(ACTION_POINTER_DOWN, 3, TOOL_TYPE_FINGER))
            assertEquals(TouchAction.UP, stroke.update(end, 7, TOOL_TYPE_ERASER))
            assertNull(stroke.update(ACTION_MOVE, 3, TOOL_TYPE_FINGER))
            assertTrue(stroke.ownsGesture)
            assertNull(stroke.update(ACTION_DOWN, 2, TOOL_TYPE_FINGER))
            assertFalse(stroke.ownsGesture)
        }
    }
}
