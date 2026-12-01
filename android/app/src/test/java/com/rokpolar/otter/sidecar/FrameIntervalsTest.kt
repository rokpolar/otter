package com.rokpolar.otter.sidecar

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class FrameIntervalsTest {
    private val ms = 1_000_000L

    @Test
    fun summarizesOnceAWindowCloses() {
        val intervals = FrameIntervals(windowNanos = 1_100 * ms)
        var time = 0L
        var summary: FrameIntervals.Summary? = null
        // 59 frames at 16 ms and one 80 ms hitch, then cross the 1.1 s window.
        repeat(60) { index ->
            time += if (index == 30) 80 * ms else 16 * ms
            assertNull(intervals.rendered(time))
        }
        while (summary == null) {
            time += 16 * ms
            summary = intervals.rendered(time)
        }
        assertEquals(16.0, summary.medianMs, 0.01)
        assertEquals(80.0, summary.maxMs, 0.01)
        assertEquals(1, summary.over50Ms)
        assertEquals(
            "Frame intervals: n=${summary.frames} median=16.0ms p95=16.0ms max=80.0ms over50ms=1",
            summary.line(),
        )
        assertNull(summary.latency)
        // The next window starts empty.
        assertNull(intervals.rendered(time + 16 * ms))
    }

    @Test
    fun reportsQueueToDisplayLatency() {
        val intervals = FrameIntervals(windowNanos = 100 * ms)
        var summary: FrameIntervals.Summary? = null
        var time = 0L
        while (summary == null) {
            time += 16 * ms
            // Each frame takes 9 ms from decoder input to the screen.
            summary = intervals.rendered(time, time - 9 * ms)
        }
        assertEquals(Triple(9.0, 9.0, 9.0), summary.latency)
        assertEquals(
            "Frame intervals: n=${summary.frames} median=16.0ms p95=16.0ms max=16.0ms over50ms=0 " +
                "latency median=9.0ms p95=9.0ms max=9.0ms",
            summary.line(),
        )
    }
}
