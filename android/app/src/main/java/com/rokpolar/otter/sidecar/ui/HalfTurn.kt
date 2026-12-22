package com.rokpolar.otter.sidecar.ui

import android.view.OrientationEventListener
import android.view.Surface
import kotlin.math.abs

/**
 * Decides when the screen may turn during a connection: only once the tablet is held upside down
 * from how the screen shows. A quarter turn would change the shape of the computer's display.
 *
 * Rotations are [Surface] ROTATION_ values; angles are [OrientationEventListener] degrees.
 */
class HalfTurn(private var rotation: Int, private val settleMillis: Long = SETTLE_MILLIS) {
    private var upsideDownSince: Long? = null

    /** Upside down, but not yet for long enough. */
    fun isSettling(now: Long): Boolean = upsideDownSince?.let { now - it < settleMillis } ?: false

    /** True while the system may turn the screen, false while it has to stay as it is. */
    fun allows(angle: Int, screen: Int, now: Long): Boolean {
        if (screen == opposite(rotation)) {
            rotation = screen
            upsideDownSince = null
        }
        if (!isHeldAs(opposite(rotation), angle)) {
            upsideDownSince = null
            // On its side (the system went by an old reading, or a split screen turned): let it back.
            return screen != rotation
        }
        val since = upsideDownSince ?: now.also { upsideDownSince = it }
        return now - since >= settleMillis
    }

    companion object {
        /** Long enough for the system to have left a quarter turn that was passed on the way. */
        const val SETTLE_MILLIS = 500L
        private const val TOLERANCE_DEGREES = 30

        private fun opposite(rotation: Int) = (rotation + 2) % 4

        /** The screen turns against the tablet: ROTATION_90 is a tablet turned to 270 degrees. */
        private fun isHeldAs(rotation: Int, angle: Int): Boolean {
            if (angle == OrientationEventListener.ORIENTATION_UNKNOWN) return false
            val upright = (360 - rotation * 90) % 360
            val apart = abs(angle - upright) % 360
            return minOf(apart, 360 - apart) <= TOLERANCE_DEGREES
        }
    }
}
