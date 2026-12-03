package com.rokpolar.otter.sidecar.input

import com.rokpolar.otter.sidecar.protocol.GesturePhase
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FingerGesturesTest {
    private val events = mutableListOf<String>()
    private val scrolled = mutableListOf<Pair<Float, Float>>()
    private val gestures =
        FingerGestures(
            slop = 10f,
            minFling = 0.1f,
            out =
                object : FingerGestures.Output {
                    override fun click(x: Float, y: Float) {
                        events += "click $x,$y"
                    }

                    override fun secondaryClick(x: Float, y: Float) {
                        events += "secondary $x,$y"
                    }

                    override fun scroll(phase: Int, x: Float, y: Float, dx: Float, dy: Float) {
                        events += "scroll $phase"
                        if (phase == GesturePhase.CHANGED || phase == GesturePhase.MOMENTUM) {
                            scrolled += dx to dy
                        }
                    }
                },
        )

    @Test
    fun tapWithSmallWobbleClicksWherePressed() {
        gestures.down(100f, 100f, 0)
        gestures.move(104f, 103f, 30)
        assertFalse(gestures.up(105f, 104f, 60))
        assertEquals(listOf("click 100.0,100.0"), events)
    }

    @Test
    fun dragScrollsAndFollowsTheFinger() {
        gestures.down(100f, 100f, 0)
        gestures.move(100f, 120f, 16)
        gestures.move(100f, 150f, 32)
        gestures.up(100f, 150f, 300)
        assertEquals(
            listOf(
                "scroll ${GesturePhase.BEGAN}",
                "scroll ${GesturePhase.CHANGED}",
                "scroll ${GesturePhase.CHANGED}",
                "scroll ${GesturePhase.ENDED}",
            ),
            events,
        )
        assertEquals(50f, scrolled.sumOf { it.second.toDouble() }.toFloat(), 0.001f)
        assertEquals(0f, scrolled.sumOf { it.first.toDouble() }.toFloat(), 0.001f)
    }

    @Test
    fun flickGlidesAndSlowsToAStop() {
        gestures.down(100f, 500f, 0)
        for (i in 1..5) gestures.move(100f, 500f - 30f * i, 16L * i)
        assertTrue(gestures.up(100f, 350f, 90))
        var time = 90L
        var frames = 0
        while (gestures.momentumFrame(time + 16)) {
            time += 16
            frames++
            assertTrue("glide never stops", frames < 500)
        }
        val glide = scrolled.drop(5).map { it.second }
        assertTrue(glide.isNotEmpty())
        assertTrue("glides upward like the flick", glide.all { it < 0 })
        assertTrue("slows down", glide.last() > glide.first())
        assertEquals("scroll ${GesturePhase.MOMENTUM_END}", events.last())
    }

    @Test
    fun liftingAfterRestingDoesNotGlide() {
        gestures.down(100f, 500f, 0)
        for (i in 1..5) gestures.move(100f, 500f - 30f * i, 16L * i)
        assertFalse(gestures.up(100f, 350f, 400))
    }

    @Test
    fun liftingAPixelAwayAfterRestingDoesNotGlide() {
        gestures.down(100f, 500f, 0)
        for (i in 1..5) gestures.move(100f, 500f - 30f * i, 16L * i)
        assertFalse(gestures.up(101f, 350f, 400))
    }

    @Test
    fun touchingDuringAGlideStopsIt() {
        gestures.down(100f, 500f, 0)
        for (i in 1..5) gestures.move(100f, 500f - 30f * i, 16L * i)
        assertTrue(gestures.up(100f, 350f, 90))
        gestures.momentumFrame(106)
        gestures.down(300f, 300f, 120)
        assertEquals("scroll ${GesturePhase.MOMENTUM_END}", events.last())
        assertFalse(gestures.momentumFrame(136))
        assertFalse(gestures.up(300f, 300f, 150))
        assertEquals("click 300.0,300.0", events.last())
    }

    @Test
    fun holdRightClicksOnceAndThenIgnoresTheFinger() {
        gestures.down(100f, 100f, 0)
        assertTrue(gestures.hold())
        gestures.move(200f, 200f, 600)
        gestures.up(200f, 200f, 700)
        assertEquals(listOf("secondary 100.0,100.0"), events)
    }

    @Test
    fun holdAfterScrollingStartsDoesNothing() {
        gestures.down(100f, 100f, 0)
        gestures.move(100f, 130f, 16)
        assertFalse(gestures.pending)
        assertFalse(gestures.hold())
        assertFalse(events.any { it.startsWith("secondary") })
    }

    @Test
    fun secondFingerEndsTheScroll() {
        gestures.down(100f, 100f, 0)
        gestures.move(100f, 130f, 16)
        gestures.cancel()
        assertEquals("scroll ${GesturePhase.ENDED}", events.last())
        gestures.up(100f, 130f, 40)
        assertEquals(1, events.count { it == "scroll ${GesturePhase.ENDED}" })
    }
}

class PenTapFilterTest {
    @Test
    fun shakyTapIsHeldAndDropped() {
        val filter = PenTapFilter(slop = 4f, holdMs = 150)
        filter.down(10f, 10f, 0)
        assertTrue(filter.hold(12f, 11f, 20))
        assertTrue(filter.isTap(60))
    }

    @Test
    fun strokeReleasesEverythingOnceItLeavesTheSlop() {
        val filter = PenTapFilter(slop = 4f, holdMs = 150)
        filter.down(10f, 10f, 0)
        assertTrue(filter.hold(12f, 10f, 10))
        assertFalse(filter.hold(20f, 10f, 20))
        assertFalse("stays released", filter.hold(10f, 10f, 30))
        assertFalse(filter.isTap(40))
    }

    @Test
    fun slowPressIsNotATap() {
        val filter = PenTapFilter(slop = 4f, holdMs = 150)
        filter.down(10f, 10f, 0)
        assertTrue(filter.hold(11f, 10f, 100))
        assertFalse(filter.isTap(200))
        assertFalse(filter.hold(11f, 10f, 160))
    }
}
