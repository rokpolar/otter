package com.rokpolar.otter.sidecar.session

import android.os.SystemClock
import android.view.Surface
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.input.TouchSender
import com.rokpolar.otter.sidecar.protocol.CameraControl
import com.rokpolar.otter.sidecar.protocol.ConfigMessage
import com.rokpolar.otter.sidecar.protocol.FrameRef
import com.rokpolar.otter.sidecar.protocol.HelloMessage
import com.rokpolar.otter.sidecar.protocol.HostCaps
import com.rokpolar.otter.sidecar.protocol.MicControl
import com.rokpolar.otter.sidecar.protocol.PacketType
import com.rokpolar.otter.sidecar.protocol.ProtocolReader
import com.rokpolar.otter.sidecar.protocol.ProtocolWriter
import com.rokpolar.otter.sidecar.protocol.decodeHostMessage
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
/** Pings go out every two seconds and a silent link ends after six, so this is often enough. */
private const val HEALTH_CHECK_MILLIS = 500L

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
    private val onCameraControl: (VideoSession, CameraControl) -> Unit = { _, _ -> },
    private val onMicControl: (VideoSession, MicControl) -> Unit = { _, _ -> },
    private val onCongested: (VideoSession) -> Unit = {},
    private val wifiFeatures: Int = 0,
    /** Set on USB sessions only: USB-assisted Wi-Fi pairing (docs/WIFI-PROTOCOL.md). */
    private val wifiPairing: UsbWifiPairing? = null,
) {
    private val closed = AtomicBoolean(false)

    @Volatile
    var touchSender: TouchSender? = null
        private set

    /** The computer has sent at least one packet. */
    @Volatile
    var answered = false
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
            }, HEALTH_CHECK_MILLIS, HEALTH_CHECK_MILLIS, TimeUnit.MILLISECONDS)
            receive(decoder, sender, health, timer != null, ::micros)
        } catch (e: Exception) {
            if (!closed.get()) Diagnostics.warn(TAG, "Connection ended", e)
        } finally {
            close()
            timer?.shutdownNow()
            decoder.release()
        }
    }

    private fun receive(
        decoder: VideoDecoder,
        sender: TouchSender,
        health: WifiHealth,
        trackWifiHealth: Boolean,
        micros: () -> Long,
    ) {
        val reader = ProtocolReader(input)
        val meter = StreamThroughputMeter(SystemClock.elapsedRealtime())
        var width = hello.width
        var height = hello.height
        while (!closed.get()) {
            val packet = reader.readPacket() ?: break
            answered = true
            when (packet.type) {
                WifiContract.PING, WifiContract.PONG -> {
                    if (trackWifiHealth && packet.bodyLength >= 12) {
                        val body =
                            packet.buffer.copyOfRange(packet.bodyOffset, packet.bodyOffset + 12)
                        health.receive(packet.type, body, micros(), sender::sendControl)?.let {
                            Diagnostics.info(TAG, "Wi-Fi RTT ${it / 1000.0} ms")
                        }
                    }
                    continue
                }
                PacketType.WIFI_PROVISION -> {
                    wifiPairing
                        ?.handleProvision(
                            packet.buffer.copyOfRange(
                                packet.bodyOffset,
                                packet.bodyOffset + packet.bodyLength,
                            )
                        )
                        ?.let { sender.sendControl(PacketType.WIFI_PROVISION_RESULT, it) }
                    continue
                }
            }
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
                    if (trackWifiHealth) health.frame(message.ptsMicros, message.packetBytes)
                    decoder.decode(message)
                    meter
                        .recordFrame(message.packetBytes, SystemClock.elapsedRealtime(), width, height)
                        ?.let { onStats(this, it) }
                }
                is HostCaps -> {
                    sender.hostGestures = message.gestures
                    Diagnostics.info(TAG, "Host $message")
                    onHostCaps(this, message)
                    wifiPairing?.offerFor(message)?.let {
                        sender.sendControl(PacketType.WIFI_OFFER, it)
                    }
                }
                is CameraControl -> onCameraControl(this, message)
                is MicControl -> onMicControl(this, message)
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
