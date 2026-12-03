package com.rokpolar.otter.sidecar.input

import android.view.MotionEvent
import com.rokpolar.otter.sidecar.protocol.TouchAction

/** A pen owns its stroke even if a palm lands first or Android reorders the pointers. */
class StylusStroke {
    var pointerId = MotionEvent.INVALID_POINTER_ID
        private set
    var ownsGesture = false
        private set

    fun reset() {
        pointerId = MotionEvent.INVALID_POINTER_ID
        ownsGesture = false
    }

    fun update(action: Int, changedId: Int, changedTool: Int): Int? {
        if (action == MotionEvent.ACTION_DOWN) reset()
        if (pointerId == MotionEvent.INVALID_POINTER_ID) {
            val down =
                action == MotionEvent.ACTION_DOWN || action == MotionEvent.ACTION_POINTER_DOWN
            val pen =
                changedTool == MotionEvent.TOOL_TYPE_STYLUS ||
                    changedTool == MotionEvent.TOOL_TYPE_ERASER
            if (!down || !pen) return null
            pointerId = changedId
            ownsGesture = true
            return TouchAction.DOWN
        }
        if (action == MotionEvent.ACTION_MOVE) return TouchAction.MOVE
        val up = action == MotionEvent.ACTION_POINTER_UP || action == MotionEvent.ACTION_UP
        if (action == MotionEvent.ACTION_CANCEL || (up && changedId == pointerId)) {
            pointerId = MotionEvent.INVALID_POINTER_ID
            // Ignore a palm still touching the screen until the next gesture starts.
            return TouchAction.UP
        }
        return null
    }
}
