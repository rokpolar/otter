package com.rokpolar.otter.sidecar

/**
 * Gaps between frames the display actually showed, summarized once per window so a benchmark
 * can read them from logcat (`scripts/bench/tablet_frames.py`). Times are nanoseconds from
 * MediaCodec's OnFrameRenderedListener; the summary is in milliseconds.
 */
class FrameIntervals(private val windowNanos: Long = 10_000_000_000L) {
    data class Summary(val frames: Int, val medianMs: Double, val p95Ms: Double, val maxMs: Double, val over50Ms: Int) {
        /** One logcat line; tablet_frames.py parses exactly this shape. */
        fun line(): String =
            "Frame intervals: n=$frames median=${"%.1f".format(java.util.Locale.US, medianMs)}ms " +
                "p95=${"%.1f".format(java.util.Locale.US, p95Ms)}ms " +
                "max=${"%.1f".format(java.util.Locale.US, maxMs)}ms over50ms=$over50Ms"
    }

    private val gaps = ArrayList<Long>()
    private var last = -1L
    private var windowStart = -1L

    /** Returns a summary when this frame closes a window, otherwise null. */
    fun rendered(nanos: Long): Summary? {
        if (last >= 0 && nanos > last) gaps += nanos - last
        last = nanos
        if (windowStart < 0) windowStart = nanos
        if (nanos - windowStart < windowNanos || gaps.isEmpty()) return null
        val sorted = gaps.sorted()
        val ms = { value: Long -> value / 1_000_000.0 }
        val summary =
            Summary(
                frames = sorted.size,
                medianMs = ms(sorted[sorted.size / 2]),
                p95Ms = ms(sorted[minOf(sorted.size - 1, (sorted.size * 95) / 100)]),
                maxMs = ms(sorted.last()),
                over50Ms = sorted.count { it > 50_000_000L },
            )
        gaps.clear()
        windowStart = nanos
        return summary
    }
}
