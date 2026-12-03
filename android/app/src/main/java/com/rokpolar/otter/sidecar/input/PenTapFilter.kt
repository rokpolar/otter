package com.rokpolar.otter.sidecar.input

import kotlin.math.hypot

/** Normalized stylus motion sample buffered while [PenTapFilter] decides tap vs. stroke. */
data class PenSample(
    val nx: Float,
    val ny: Float,
    val pressure: Float,
    val tiltX: Float,
    val tiltY: Float,
)

/**
 * Holds back pen motion right after the pen touches down, so a tap with a slightly shaky pen
 * is a click rather than a tiny drag. Motion is held until the pen leaves the slop or [holdMs]
 * passes, then sent in full, so strokes lose nothing.
 */
class PenTapFilter(private val slop: Float, private val holdMs: Long = 150L) {
    private var startX = 0f
    private var startY = 0f
    private var startTime = 0L
    private var holding = false

    fun down(x: Float, y: Float, time: Long) {
        startX = x
        startY = y
        startTime = time
        holding = true
    }

    /** True while this sample should wait; once false it stays false until the next [down]. */
    fun hold(x: Float, y: Float, time: Long): Boolean {
        if (holding && (hypot(x - startX, y - startY) > slop || time - startTime >= holdMs)) {
            holding = false
        }
        return holding
    }

    /** True when the pen lifts while motion is still held: drop it and send a clean click. */
    fun isTap(time: Long): Boolean = holding && time - startTime < holdMs
}
