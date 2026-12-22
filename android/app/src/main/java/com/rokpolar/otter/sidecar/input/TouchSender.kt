package com.rokpolar.otter.sidecar.input

import com.rokpolar.otter.sidecar.input.UplinkWriter.Event
import com.rokpolar.otter.sidecar.protocol.GestureMessage
import com.rokpolar.otter.sidecar.protocol.PacketType
import com.rokpolar.otter.sidecar.protocol.TouchMessage
import java.io.OutputStream

/** Turns touch, pen and gestures into packets for the [uplink], which it shares with the camera and microphone. */
class TouchSender(val uplink: UplinkWriter) {
    constructor(
        output: OutputStream,
        onFailure: () -> Unit = { output.close() },
    ) : this(UplinkWriter(output, onFailure))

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
        uplink.enqueue(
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
        uplink.enqueue(Event(PacketType.GESTURE, -1, -1, body))
    }

    /** A control packet (e.g. WIFI_OFFER), kept in order with input and never coalesced. */
    fun sendControl(type: Int, body: ByteArray) {
        uplink.enqueue(Event(type, -1, -1, body))
    }

    fun stop() = uplink.stop()
}
