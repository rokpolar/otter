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
import com.rokpolar.otter.sidecar.video.VideoDecoder
import com.rokpolar.otter.sidecar.wifi.UsbWifiPairing
import com.rokpolar.otter.sidecar.wifi.WifiContract
import com.rokpolar.otter.sidecar.wifi.WifiHealth
import java.io.InputStream
import java.io.OutputStream
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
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
    private val onCongested: (VideoSession) -> Unit = {},
    private val wifiFeatures: Int = 0,
    /** Set on USB sessions only: USB-assisted Wi-Fi pairing (docs/WIFI-PROTOCOL.md). */
    private val wifiPairing: UsbWifiPairing? = null,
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
        val timer = if (wifiFeatures != 0) Executors.newSingleThreadScheduledExecutor() else null
        fun micros() = System.nanoTime() / 1000
        val health = WifiHealth(wifiFeatures, micros())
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
            timer?.scheduleWithFixedDelay({
                if (closed.get()) return@scheduleWithFixedDelay
                if (!health.tick(micros(), decoder.framesDecoded.get(), decoder.backlog, sender::sendControl)) {
                    Diagnostics.info(TAG, "Wi-Fi heartbeat timed out")
                    close()
                } else if (health.shouldSuggest()) onCongested(this)
            }, 100, 100, TimeUnit.MILLISECONDS)
            val reader = ProtocolReader(input)
            val meter = StreamThroughputMeter(SystemClock.elapsedRealtime())
            var width = hello.width
            var height = hello.height
            var configured = false
            while (!closed.get()) {
                val packet = reader.readPacket() ?: break
                when (packet.type) {
                    WifiContract.PING, WifiContract.PONG -> if (timer != null && packet.bodyLength >= 12) {
                        val body = packet.buffer.copyOfRange(packet.bodyOffset, packet.bodyOffset + 12)
                        health.receive(packet.type, body, micros(), sender::sendControl)?.let {
                            Diagnostics.info(TAG, "Wi-Fi RTT ${it / 1000.0} ms")
                        }
                    }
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
                        if (timer != null) health.frame(frame.ptsMicros, packet.bodyLength + 5)
                        decoder.decode(frame)
                        meter
                            .recordFrame(
                                packetBytes = packet.bodyLength + 5,
                                nowMillis = SystemClock.elapsedRealtime(),
                                width = width,
                                height = height,
                            )
                            ?.let { stats -> onStats(this, stats) }
                    }
                    PacketType.CAPS ->
                        HostCaps.parse(packet.buffer, packet.bodyOffset, packet.bodyLength)?.let {
                            caps ->
                            touchSender?.hostGestures = caps.gestures
                            Diagnostics.info(TAG, "Host $caps")
                            onHostCaps(this, caps)
                            wifiPairing?.offerFor(caps)?.let {
                                touchSender?.sendControl(PacketType.WIFI_OFFER, it)
                            }
                        }
                    PacketType.WIFI_PROVISION ->
                        wifiPairing
                            ?.handleProvision(
                                packet.buffer.copyOfRange(
                                    packet.bodyOffset,
                                    packet.bodyOffset + packet.bodyLength,
                                )
                            )
                            ?.let { touchSender?.sendControl(PacketType.WIFI_PROVISION_RESULT, it) }
                    // Optional packet types from a newer host are ignored (docs/PROTOCOL.md).
                    else -> Unit
                }
            }
        } catch (e: Exception) {
            if (!closed.get()) Diagnostics.warn(TAG, "Connection ended", e)
        } finally {
            close()
            timer?.shutdownNow()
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
