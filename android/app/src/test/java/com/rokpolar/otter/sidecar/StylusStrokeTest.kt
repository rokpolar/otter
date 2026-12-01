package com.rokpolar.otter.sidecar

import android.view.MotionEvent.*
import org.junit.Assert.*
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
