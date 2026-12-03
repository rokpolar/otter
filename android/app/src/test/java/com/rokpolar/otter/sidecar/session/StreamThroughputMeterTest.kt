package com.rokpolar.otter.sidecar.session

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class StreamThroughputMeterTest {
    @Test
    fun emitsStatsWhenSampleWindowCompletesAndResetsCounters() {
        val meter = StreamThroughputMeter(startMillis = 1_000L, windowMillis = 2_000L)
        repeat(59) { i ->
            assertNull(meter.recordFrame(packetBytes = 10_000, nowMillis = 1_000L + (i + 1) * 30L, width = 1920, height = 1200))
        }
        val stats = requireNotNull(meter.recordFrame(packetBytes = 10_000, nowMillis = 3_000L, width = 1920, height = 1200))
        assertEquals(1920, stats.width)
        assertEquals(1200, stats.height)
        assertEquals(30L, stats.fps)
        assertEquals(2.4, stats.mbps, 0.01)
        assertNull(meter.recordFrame(packetBytes = 10_000, nowMillis = 3_100L, width = 1920, height = 1200))
    }
}
