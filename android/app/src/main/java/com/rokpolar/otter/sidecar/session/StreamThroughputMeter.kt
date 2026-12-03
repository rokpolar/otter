package com.rokpolar.otter.sidecar.session

/** Received-stream measurements over the last sample window; the UI formats them. */
data class StreamStats(val width: Int, val height: Int, val fps: Long, val mbps: Double)

/** Accumulates frame counts and wire bytes over fixed windows to produce [StreamStats]. */
class StreamThroughputMeter(
    startMillis: Long,
    private val windowMillis: Long = 2_000L,
) {
    private var frames = 0
    private var bytes = 0L
    private var sampleStartMillis = startMillis

    fun recordFrame(packetBytes: Int, nowMillis: Long, width: Int, height: Int): StreamStats? {
        frames++
        bytes += packetBytes
        val elapsed = nowMillis - sampleStartMillis
        if (elapsed < windowMillis) return null
        val fps = frames * 1000L / elapsed
        val mbps = bytes * 8.0 / (elapsed * 1000.0)
        frames = 0
        bytes = 0L
        sampleStartMillis = nowMillis
        return StreamStats(width, height, fps, mbps)
    }
}
