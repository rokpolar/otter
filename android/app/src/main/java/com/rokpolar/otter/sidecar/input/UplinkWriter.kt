package com.rokpolar.otter.sidecar.input

import com.rokpolar.otter.sidecar.protocol.CameraMessages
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
 * 2. (Audio goes here once the microphone is added.)
 * 3. Camera: one packet being written and one waiting. It drops frames instead of piling them up,
 *    and never counts toward the limit above.
 */
class UplinkWriter(
    private val output: OutputStream,
    private val onFailure: () -> Unit = { output.close() },
) {
    class Event(val type: Int, val action: Int, val tool: Int, val body: ByteArray)

    private val lock = Object()
    private val pending = ArrayDeque<Event>()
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
    fun startCamera(streamId: Int, body: ByteArray): Boolean = offer { it.start(streamId, body) }

    /** Ends the stream and forgets what has not been sent of it. */
    fun stopCamera(streamId: Int, body: ByteArray): Boolean = offer { it.stop(streamId, body) }

    /** Never blocks. See [CameraOffer] for what the encoder has to do next. */
    fun sendCameraFrame(streamId: Int, idr: Boolean, body: ByteArray): CameraOffer =
        synchronized(lock) {
            if (stopped) return CameraOffer.CLOSED
            camera.offer(streamId, idr, body).also { lock.notifyAll() }
        }

    private fun offer(change: (CameraLane) -> Unit): Boolean =
        synchronized(lock) {
            if (stopped) return false
            change(camera)
            lock.notifyAll()
            true
        }

    private fun drain() {
        try {
            while (true) {
                val event =
                    synchronized(lock) {
                        while (!stopped && pending.isEmpty() && camera.isEmpty) lock.wait()
                        if (stopped) return
                        pending.pollFirst() ?: camera.next()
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

/**
 * What waits to be sent of the camera: at most the end of one stream, the start of the next, and one
 * frame. Every frame but an IDR builds on the one before it, so once a frame is dropped the
 * computer gets none until the next IDR.
 */
internal class CameraLane {
    private val changes = ArrayDeque<UplinkWriter.Event>()
    private var frame: UplinkWriter.Event? = null
    private var stream: Int? = null
    private var waitingForIdr = true

    val isEmpty: Boolean
        get() = changes.isEmpty() && frame == null

    fun start(streamId: Int, body: ByteArray) {
        // The computer takes a START as the end of any earlier stream.
        changes.clear()
        changes.addLast(event(PacketType.CAMERA_START, body))
        frame = null
        stream = streamId
        waitingForIdr = true
    }

    fun stop(streamId: Int, body: ByteArray) {
        if (stream != streamId) return
        stream = null
        frame = null
        // Also after a START that is still waiting: it may have replaced the STOP of the stream before.
        changes.addLast(event(PacketType.CAMERA_STOP, body))
    }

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

    fun next(): UplinkWriter.Event =
        changes.pollFirst() ?: checkNotNull(frame).also { frame = null }

    fun clear() {
        changes.clear()
        frame = null
        stream = null
    }

    private fun event(type: Int, body: ByteArray) = UplinkWriter.Event(type, -1, -1, body)
}
