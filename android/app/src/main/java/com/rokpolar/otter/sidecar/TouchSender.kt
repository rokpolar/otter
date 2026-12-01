package com.rokpolar.otter.sidecar

import java.io.OutputStream
import java.util.ArrayDeque

/** Coalesces pending motion, preserving DOWN/UP ordering and bounded memory. */
class TouchSender(
    private val output: OutputStream,
    private val onFailure: () -> Unit = { output.close() },
) {
    private data class Event(val action: Int, val tool: Int, val body: ByteArray)

    private val lock = Object()
    private val pending = ArrayDeque<Event>()
    private var stopped = false
    private val worker = Thread({ drain() }, "OtterTouch").also { it.start() }

    fun send(
        action: Int,
        tool: Int,
        nx: Float,
        ny: Float,
        pressure: Float,
        tiltX: Float = 0f,
        tiltY: Float = 0f,
    ) {
        val event =
            Event(
                action,
                tool,
                TouchMessage.serialize(action, tool, nx, ny, pressure, tiltX, tiltY),
            )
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
                if (pending.size >= 256) {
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
                ProtocolWriter.writePacket(PacketType.TOUCH, event.body, output)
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
}
