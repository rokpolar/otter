package com.rokpolar.otter.sidecar.input

import com.rokpolar.otter.sidecar.protocol.GestureMessage
import com.rokpolar.otter.sidecar.protocol.PacketType
import com.rokpolar.otter.sidecar.protocol.ProtocolWriter
import com.rokpolar.otter.sidecar.protocol.TouchAction
import com.rokpolar.otter.sidecar.protocol.TouchMessage
import com.rokpolar.otter.sidecar.protocol.TouchTool
import java.io.OutputStream
import java.util.ArrayDeque

/** Coalesces pending motion, preserving DOWN/UP ordering and bounded memory. */
class TouchSender(
    private val output: OutputStream,
    private val onFailure: () -> Unit = { output.close() },
) {
    private class Event(val type: Int, val action: Int, val tool: Int, val body: ByteArray)

    private val lock = Object()
    private val pending = ArrayDeque<Event>()
    private var stopped = false
    private val worker = Thread({ drain() }, "OtterTouch").also { it.start() }

    /** Set from the host's CAPS: finger gestures go out as GESTURE packets instead of a mouse. */
    @Volatile var hostGestures = false

    fun send(
        action: Int,
        tool: Int,
        nx: Float,
        ny: Float,
        pressure: Float,
        tiltX: Float = 0f,
        tiltY: Float = 0f,
    ) {
        enqueue(
            Event(
                PacketType.TOUCH,
                action,
                tool,
                TouchMessage.serialize(action, tool, nx, ny, pressure, tiltX, tiltY),
            )
        )
    }

    /** [nx]/[ny] are 0..1 within the video; [dx]/[dy] are finger movement as a fraction of it. */
    fun sendGesture(kind: Int, phase: Int, nx: Float, ny: Float, dx: Float, dy: Float) {
        val body =
            GestureMessage.serialize(
                kind,
                phase,
                GestureMessage.position(nx),
                GestureMessage.position(ny),
                GestureMessage.delta(dx),
                GestureMessage.delta(dy),
            )
        enqueue(Event(PacketType.GESTURE, -1, -1, body))
    }

    /** A control packet (e.g. WIFI_OFFER), kept in order with input and never coalesced. */
    fun sendControl(type: Int, body: ByteArray) {
        enqueue(Event(type, -1, -1, body))
    }

    private fun enqueue(event: Event) {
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

    private fun drain() {
        try {
            while (true) {
                val event =
                    synchronized(lock) {
                        while (!stopped && pending.isEmpty()) lock.wait()
                        if (stopped) return
                        pending.removeFirst()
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
            lock.notifyAll()
        }
        worker.interrupt()
    }

    private companion object {
        const val MAX_QUEUE_SIZE = 256
    }
}
