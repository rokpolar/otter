package com.rokpolar.otter.sidecar.video

import java.util.Locale

/**
 * Gaps between frames leaving the decoder, and each frame's decoder input -> output time,
 * summarized once per window so a benchmark can read them from logcat
 * (`scripts/bench/tablet.py`). Times are System.nanoTime(); the summary is in milliseconds.
 */
class FrameIntervals(private val windowNanos: Long = 10_000_000_000L) {
    data class Summary(
        val frames: Int,
        val medianMs: Double,
        val p95Ms: Double,
        val maxMs: Double,
        val over50Ms: Int,
        /** Frame handed to the decoder -> decoded frame out; null when no frame could be matched. */
        val latency: Triple<Double, Double, Double>? = null,
    ) {
        /** One logcat line; scripts/bench/tablet.py parses exactly this shape. */
        fun line(): String {
            val base =
                "Frame intervals: n=$frames median=${ms(medianMs)}ms p95=${ms(p95Ms)}ms " +
                    "max=${ms(maxMs)}ms over50ms=$over50Ms"
            return latency?.let { (median, p95, max) ->
                "$base latency median=${ms(median)}ms p95=${ms(p95)}ms max=${ms(max)}ms"
            } ?: base
        }

        private fun ms(value: Double) = "%.1f".format(Locale.US, value)
    }

    private val gaps = ArrayList<Long>()
    private val latencies = ArrayList<Long>()
    private var last = -1L
    private var windowStart = -1L

    /** Returns a summary when this frame closes a window, otherwise null. */
    fun rendered(nanos: Long, queuedNanos: Long? = null): Summary? {
        if (queuedNanos != null && nanos >= queuedNanos) latencies += nanos - queuedNanos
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
                latency =
                    latencies.sorted().takeIf { it.isNotEmpty() }?.let { values ->
                        Triple(
                            ms(values[values.size / 2]),
                            ms(values[minOf(values.size - 1, (values.size * 95) / 100)]),
                            ms(values.last()),
                        )
                    },
            )
        gaps.clear()
        latencies.clear()
        windowStart = nanos
        return summary
    }
}
