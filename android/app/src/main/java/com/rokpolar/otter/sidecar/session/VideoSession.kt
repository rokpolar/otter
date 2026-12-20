package com.rokpolar.otter.sidecar.session

import android.os.SystemClock
import android.view.Surface
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.input.TouchSender
import com.rokpolar.otter.sidecar.protocol.ConfigMessage
import com.rokpolar.otter.sidecar.protocol.FrameRef
import com.rokpolar.otter.sidecar.protocol.HelloMessage
import com.rokpolar.otter.sidecar.protocol.HostCaps
import com.rokpolar.otter.sidecar.protocol.PacketType
import com.rokpolar.otter.sidecar.protocol.ProtocolReader
import com.rokpolar.otter.sidecar.protocol.ProtocolWriter
import com.rokpolar.otter.sidecar.protocol.decodeHostMessage
import com.rokpolar.otter.sidecar.video.VideoDecoder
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
        val decoder =
            VideoDecoder(surface, onOutputFailure = { close() }) {
                if (!closed.get()) onRendered(this)
            }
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
            receive(decoder, sender)
        } catch (e: Exception) {
            if (!closed.get()) Diagnostics.warn(TAG, "Connection ended", e)
        } finally {
            close()
            decoder.release()
        }
    }

    private fun receive(decoder: VideoDecoder, sender: TouchSender) {
        val reader = ProtocolReader(input)
        val meter = StreamThroughputMeter(SystemClock.elapsedRealtime())
        var width = hello.width
        var height = hello.height
        while (!closed.get()) {
            val packet = reader.readPacket() ?: break
            when (val message = packet.decodeHostMessage()) {
                is ConfigMessage -> {
                    width = message.width ?: hello.width
                    height = message.height ?: hello.height
                    require(width in 1..8192 && height in 1..8192)
                    check(surface.isValid) { "Video surface is unavailable" }
                    decoder.configure(message, width, height)
                    Diagnostics.info(TAG, "Video ${width}x$height configured")
                    onConfigured(this, width, height)
                }
                is FrameRef -> {
                    decoder.decode(message)
                    meter
                        .recordFrame(message.packetBytes, SystemClock.elapsedRealtime(), width, height)
                        ?.let { onStats(this, it) }
                }
                is HostCaps -> {
                    sender.hostGestures = message.gestures
                    Diagnostics.info(TAG, "Host $message")
                    onHostCaps(this, message)
                }
                null -> continue
            }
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
