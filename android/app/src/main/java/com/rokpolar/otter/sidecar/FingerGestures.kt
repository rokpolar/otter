package com.rokpolar.otter.sidecar

import kotlin.math.exp
import kotlin.math.hypot

/**
 * One finger on a host that understands GESTURE (CAPS gestures bit), the way a tablet works: tap
 * clicks, drag scrolls and keeps gliding after a flick, touch and hold right-clicks.
 *
 * Coordinates are view pixels and times are milliseconds, so tests drive it without a device.
 */
class FingerGestures(
    private val slop: Float,
    /** Slowest lift-off speed, in px/ms, that still glides on. */
    private val minFling: Float,
    private val out: Output,
) {
    interface Output {
        fun click(x: Float, y: Float)

        fun secondaryClick(x: Float, y: Float)

        fun scroll(phase: Int, x: Float, y: Float, dx: Float, dy: Float)
    }

    private enum class State { IDLE, PENDING, SCROLLING, HELD }

    private var state = State.IDLE
    private var startX = 0f
    private var startY = 0f
    private var lastX = 0f
    private var lastY = 0f
    private var lastTime = 0L
    private var velocityX = 0f
    private var velocityY = 0f
    private var momentumTime = NO_MOMENTUM

    /** True until the finger moves past the slop or is held: the hold timer still matters. */
    val pending: Boolean
        get() = state == State.PENDING

    fun down(x: Float, y: Float, time: Long) {
        stopMomentum()
        state = State.PENDING
        startX = x
        startY = y
        lastX = x
        lastY = y
        lastTime = time
        velocityX = 0f
        velocityY = 0f
    }

    fun move(x: Float, y: Float, time: Long) {
        when (state) {
            State.PENDING ->
                if (hypot(x - startX, y - startY) > slop) {
                    state = State.SCROLLING
                    out.scroll(GesturePhase.BEGAN, startX, startY, 0f, 0f)
                    step(x, y, time)
                }
            State.SCROLLING -> step(x, y, time)
            State.IDLE,
            State.HELD -> Unit
        }
    }

    /** Returns true when the scroll glides on: call [momentumFrame] every frame until it returns false. */
    fun up(x: Float, y: Float, time: Long): Boolean {
        val previous = state
        state = State.IDLE
        when (previous) {
            // The press point, not the lift point: a finger rolls a little as it lifts.
            State.PENDING -> out.click(startX, startY)
            State.SCROLLING -> {
                // A finger that rested before lifting does not fling, even if it rolls a pixel as it lifts.
                val rested = time - lastTime > REST_MS
                if (x != lastX || y != lastY) step(x, y, time)
                out.scroll(GesturePhase.ENDED, startX, startY, 0f, 0f)
                if (rested) return false
                if (hypot(velocityX, velocityY) >= minFling) {
                    momentumTime = time
                    return true
                }
            }
            State.IDLE,
            State.HELD -> Unit
        }
        return false
    }

    /** The hold timer fired. Returns true when that became a secondary click. */
    fun hold(): Boolean {
        if (state != State.PENDING) return false
        state = State.HELD
        out.secondaryClick(startX, startY)
        return true
    }

    /** A second finger landed or Android cancelled the gesture. */
    fun cancel() {
        if (state == State.SCROLLING) out.scroll(GesturePhase.ENDED, startX, startY, 0f, 0f)
        state = State.IDLE
        stopMomentum()
    }

    fun momentumFrame(time: Long): Boolean {
        if (momentumTime == NO_MOMENTUM) return false
        val dt = (time - momentumTime).coerceAtLeast(1L).toFloat()
        momentumTime = time
        val decay = exp(-dt / GLIDE_MS)
        // Distance covered while the speed decays exponentially over dt.
        val dx = velocityX * GLIDE_MS * (1 - decay)
        val dy = velocityY * GLIDE_MS * (1 - decay)
        velocityX *= decay
        velocityY *= decay
        if (hypot(velocityX, velocityY) < minFling / 4) {
            momentumTime = NO_MOMENTUM
            out.scroll(GesturePhase.MOMENTUM_END, startX, startY, 0f, 0f)
            return false
        }
        out.scroll(GesturePhase.MOMENTUM, startX, startY, dx, dy)
        return true
    }

    private fun step(x: Float, y: Float, time: Long) {
        val dx = x - lastX
        val dy = y - lastY
        val dt = (time - lastTime).coerceAtLeast(1L).toFloat()
        // Smoothed, so one jittery last sample does not decide the fling.
        velocityX = 0.6f * dx / dt + 0.4f * velocityX
        velocityY = 0.6f * dy / dt + 0.4f * velocityY
        lastX = x
        lastY = y
        lastTime = time
        out.scroll(GesturePhase.CHANGED, startX, startY, dx, dy)
    }

    private fun stopMomentum() {
        if (momentumTime == NO_MOMENTUM) return
        momentumTime = NO_MOMENTUM
        out.scroll(GesturePhase.MOMENTUM_END, startX, startY, 0f, 0f)
    }

    private companion object {
        const val NO_MOMENTUM = Long.MIN_VALUE
        const val REST_MS = 100L
        /** iOS-like glide: speed falls to 37% every 325 ms. */
        const val GLIDE_MS = 325f
    }
}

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
