package com.rokpolar.otter.sidecar.input

import com.rokpolar.otter.sidecar.protocol.CameraMessages
import com.rokpolar.otter.sidecar.protocol.MicMessages
import com.rokpolar.otter.sidecar.protocol.PacketType
import com.rokpolar.otter.sidecar.protocol.ProtocolWriter
import com.rokpolar.otter.sidecar.protocol.TouchAction
import com.rokpolar.otter.sidecar.protocol.TouchTool
import java.io.OutputStream
import java.util.ArrayDeque

/**
 * The only thread that writes to the computer after HELLO. It always takes the most urgent packet:
 *
 * 1. Input and control: touch, pen, gestures, heartbeats. Never dropped; if the computer stops
 *    reading and 256 of them pile up, the connection ends.
 * 2. Microphone: up to 100 ms of sound waits. When there is more, the oldest goes.
 * 3. Camera: one packet being written and one waiting. It drops frames instead of piling them up.
 *
 * Neither the microphone nor the camera counts toward the limit for input.
 */
class UplinkWriter(
    private val output: OutputStream,
    private val onFailure: () -> Unit = { output.close() },
) {
    class Event(val type: Int, val action: Int, val tool: Int, val body: ByteArray)

    private val lock = Object()
    private val pending = ArrayDeque<Event>()
    private val mic = MicLane()
    private val camera = CameraLane()
    private var stopped = false
    private val worker = Thread({ drain() }, "OtterUplink").also { it.start() }

    /** Input and control, in order. Replaces pointer motion that has not been sent yet. */
    fun enqueue(event: Event) {
        val action = event.action
        val tool = event.tool
        val overflow =
            synchronized(lock) {
                if (stopped) return
                val last = pending.peekLast()
                // Keep all pen samples for ink. Coalesce pointer motion only.
                if (
                    (action == TouchAction.HOVER ||
                        (action == TouchAction.MOVE && tool == TouchTool.FINGER)) &&
                        last?.action == action &&
                        last.tool == tool
                ) {
                    pending.removeLast()
                }
                if (pending.size >= MAX_QUEUE_SIZE) {
                    true
                } else {
                    pending.addLast(event)
                    lock.notifyAll()
                    false
                }
            }
        if (overflow) {
            // Losing DOWN/UP can leave a pressed mouse button on the host.
            // A broken connection makes the host cancel input instead.
            fail()
        }
    }

    /** Announces a camera stream. Frames of any other stream are refused from here on. */
    fun startCamera(streamId: Int, body: ByteArray): Boolean = change { camera.start(streamId, body) }

    /** Ends the stream and forgets what has not been sent of it. */
    fun stopCamera(streamId: Int, body: ByteArray): Boolean = change { camera.stop(streamId, body) }

    /** Never blocks. See [CameraOffer] for what the encoder has to do next. */
    fun sendCameraFrame(streamId: Int, idr: Boolean, body: ByteArray): CameraOffer =
        synchronized(lock) {
            if (stopped) return CameraOffer.CLOSED
            camera.offer(streamId, idr, body).also { lock.notifyAll() }
        }

    /** Announces a microphone stream. Sound of any other stream is refused from here on. */
    fun startMic(streamId: Int, body: ByteArray): Boolean = change { mic.start(streamId, body) }

    /** Ends the stream and forgets what has not been sent of it. */
    fun stopMic(streamId: Int, body: ByteArray): Boolean = change { mic.stop(streamId, body) }

    /** Never blocks. Takes [body], a MIC_DATA body, over: it may still be marked as following a gap. */
    fun sendMicData(streamId: Int, body: ByteArray): MicOffer =
        synchronized(lock) {
            if (stopped) return MicOffer.CLOSED
            mic.offer(streamId, body).also { lock.notifyAll() }
        }

    private fun change(edit: () -> Unit): Boolean =
        synchronized(lock) {
            if (stopped) return false
            edit()
            lock.notifyAll()
            true
        }

    private fun drain() {
        try {
            while (true) {
                val event =
                    synchronized(lock) {
                        while (!stopped && pending.isEmpty() && mic.isEmpty && camera.isEmpty) lock.wait()
                        if (stopped) return
                        pending.pollFirst() ?: mic.next() ?: checkNotNull(camera.next())
                    }
                ProtocolWriter.writePacket(event.type, event.body, output)
            }
        } catch (_: Exception) {
            fail()
        }
    }

    private fun fail() {
        stop()
        runCatching { onFailure() }
    }

    fun stop() {
        synchronized(lock) {
            stopped = true
            pending.clear()
            mic.clear()
            camera.clear()
            lock.notifyAll()
        }
        worker.interrupt()
    }

    private companion object {
        const val MAX_QUEUE_SIZE = 256
    }
}

enum class CameraOffer {
    QUEUED,
    /** Dropped, and so is everything up to the next IDR. Sent once per gap: ask the encoder for one. */
    NEEDS_IDR,
    /** Dropped while waiting for an IDR that was already asked for. */
    DROPPED,
    /** The connection or this stream has ended: stop the camera. */
    CLOSED,
}

enum class MicOffer {
    QUEUED,
    /** Queued, but the oldest sound that was waiting had to go. */
    DROPPED_OLDEST,
    /** The connection or this stream has ended: stop the microphone. */
    CLOSED,
}

/**
 * What waits to be sent of one stream after another: at most the end of one, the start of the next,
 * and the media of the current one.
 */
internal abstract class MediaLane(private val startType: Int, private val stopType: Int) {
    private val changes = ArrayDeque<UplinkWriter.Event>()
    protected var stream: Int? = null
        private set

    val isEmpty: Boolean
        get() = changes.isEmpty() && !hasMedia

    protected abstract val hasMedia: Boolean

    protected abstract fun nextMedia(): UplinkWriter.Event?

    protected abstract fun forgetMedia()

    fun start(streamId: Int, body: ByteArray) {
        // The computer takes a START as the end of any earlier stream.
        changes.clear()
        changes.addLast(event(startType, body))
        forgetMedia()
        stream = streamId
    }

    fun stop(streamId: Int, body: ByteArray) {
        if (stream != streamId) return
        stream = null
        forgetMedia()
        // Also after a START that is still waiting: it may have replaced the STOP of the stream before.
        changes.addLast(event(stopType, body))
    }

    fun next(): UplinkWriter.Event? = changes.pollFirst() ?: nextMedia()

    fun clear() {
        changes.clear()
        forgetMedia()
        stream = null
    }

    protected fun event(type: Int, body: ByteArray) = UplinkWriter.Event(type, -1, -1, body)
}

/** Sound that is late is worth less than sound that is new, so the oldest goes first. */
internal class MicLane : MediaLane(PacketType.MIC_START, PacketType.MIC_STOP) {
    private val waiting = ArrayDeque<UplinkWriter.Event>()

    override val hasMedia: Boolean
        get() = waiting.isNotEmpty()

    fun offer(streamId: Int, body: ByteArray): MicOffer {
        if (stream != streamId) return MicOffer.CLOSED
        waiting.addLast(event(PacketType.MIC_DATA, body))
        if (waiting.size <= MAX_WAITING) return MicOffer.QUEUED
        waiting.removeFirst()
        // Whatever goes out next follows the gap.
        MicMessages.markDiscontinuity(waiting.first().body)
        return MicOffer.DROPPED_OLDEST
    }

    override fun nextMedia(): UplinkWriter.Event? = waiting.pollFirst()

    override fun forgetMedia() = waiting.clear()

    companion object {
        /** 100 ms in packets of 20 ms. */
        const val MAX_WAITING = 5
    }
}

/**
 * At most one frame waits. Every frame but an IDR builds on the one before it, so once a frame is
 * dropped the computer gets none until the next IDR.
 */
internal class CameraLane : MediaLane(PacketType.CAMERA_START, PacketType.CAMERA_STOP) {
    private var frame: UplinkWriter.Event? = null
    private var waitingForIdr = true

    override val hasMedia: Boolean
        get() = frame != null

    fun offer(streamId: Int, idr: Boolean, body: ByteArray): CameraOffer {
        if (stream != streamId) return CameraOffer.CLOSED
        if (!idr && waitingForIdr) return CameraOffer.DROPPED
        val tooLarge = body.size + 1 > CameraMessages.MAX_PACKET_BYTES
        if (tooLarge || (frame != null && !idr)) {
            // The waiting frame still follows from what was sent, so that one stays.
            waitingForIdr = true
            return CameraOffer.NEEDS_IDR
        }
        frame = event(PacketType.CAMERA_FRAME, body)
        waitingForIdr = false
        return CameraOffer.QUEUED
    }

    override fun nextMedia(): UplinkWriter.Event? = frame.also { frame = null }

    override fun forgetMedia() {
        frame = null
        waitingForIdr = true
    }
}
