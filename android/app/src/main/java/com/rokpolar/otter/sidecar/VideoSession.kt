package com.rokpolar.otter.sidecar

import android.os.SystemClock
import android.view.Surface
import java.io.InputStream
import java.io.OutputStream
import java.util.concurrent.atomic.AtomicBoolean

private const val TAG = "Otter.VideoSession"

/** Owns one connection. Only its reader thread configures or releases the decoder. */
class VideoSession(
    private val input: InputStream,
    private val output: OutputStream,
    private val surface: Surface,
    private val hello: HelloMessage,
    private val onConfigured: (VideoSession, Int, Int) -> Unit,
    private val onRendered: (VideoSession) -> Unit,
    private val onStats: (VideoSession, StreamStats) -> Unit,
    private val onHostCaps: (VideoSession, HostCaps) -> Unit,
) {
    private val closed = AtomicBoolean(false)
    @Volatile
    var touchSender: TouchSender? = null
        private set

    fun run() {
        val decoder = VideoDecoder(surface, onOutputFailure = { close() }) { if (!closed.get()) onRendered(this) }
        try {
            if (closed.get()) return
            ProtocolWriter.writePacket(PacketType.HELLO, hello.serialize(), output)
            val sender = TouchSender(output, onFailure = { close() })
            touchSender = sender
            if (closed.get()) {
                sender.stop()
                touchSender = null
                return
            }
            val reader = ProtocolReader(input)
            var width = hello.width
            var height = hello.height
            var frames = 0
            var bytes = 0L
            var configured = false
            var sampleStart = SystemClock.elapsedRealtime()
            while (!closed.get()) {
                val packet = reader.readPacket() ?: break
                when (packet.type) {
                    PacketType.CONFIG -> {
                        val config =
                            ConfigMessage.parse(
                                packet.buffer,
                                packet.bodyOffset,
                                packet.bodyLength,
                            ) ?: error("Invalid video configuration")
                        width = config.width ?: hello.width
                        height = config.height ?: hello.height
                        require(width in 1..8192 && height in 1..8192)
                        check(surface.isValid) { "Video surface is unavailable" }
                        decoder.configure(config.sps, config.pps, width, height)
                        configured = true
                        Diagnostics.info(TAG, "Video ${width}x$height configured")
                        onConfigured(this, width, height)
                    }
                    PacketType.FRAME -> {
                        check(configured) { "Video frame arrived before configuration" }
                        val frame =
                            FrameRef.parse(
                                packet.buffer,
                                packet.bodyOffset,
                                packet.bodyLength,
                            ) ?: error("Invalid video frame")
                        decoder.decode(frame)
                        frames++
                        bytes += packet.bodyLength + 5
                        val now = SystemClock.elapsedRealtime()
                        val elapsed = now - sampleStart
                        if (elapsed >= 2000) {
                            val fps = frames * 1000L / elapsed
                            val mbps = bytes * 8.0 / (elapsed * 1000.0)
                            onStats(this, StreamStats(width, height, fps, mbps))
                            frames = 0
                            bytes = 0
                            sampleStart = now
                        }
                    }
                    PacketType.CAPS ->
                        HostCaps.parse(packet.buffer, packet.bodyOffset, packet.bodyLength)
                            ?.let { caps ->
                                touchSender?.hostGestures = caps.gestures
                                Diagnostics.info(TAG, "Host $caps")
                                onHostCaps(this, caps)
                            }
                    // Optional packet types from a newer host are ignored (docs/PROTOCOL.md).
                    else -> Unit
                }
            }
        } catch (e: Exception) {
            if (!closed.get()) Diagnostics.warn(TAG, "Connection ended", e)
        } finally {
            close()
            decoder.release()
        }
    }

    /** Closing the transport wakes blocked reads and writes without joining on the UI thread. */
    fun close() {
        if (!closed.compareAndSet(false, true)) return
        touchSender?.stop()
        touchSender = null
        try {
            input.close()
        } catch (_: Exception) {}
        try {
            output.close()
        } catch (_: Exception) {}
    }
}

/** Received-stream measurements over the last sample window; the UI formats them. */
data class StreamStats(val width: Int, val height: Int, val fps: Long, val mbps: Double)
