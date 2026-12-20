package com.rokpolar.otter.sidecar.protocol

import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.roundToInt

data class HelloMessage(
    val version: Int,
    val width: Int,
    val height: Int,
    val density: Int,
    val fps: Int = 60,
    val bitrateMbps: Int = 18,
) {
    fun serialize(): ByteArray {
        val buf = ByteBuffer.allocate(18).order(ByteOrder.LITTLE_ENDIAN)
        buf.putShort(version.toShort())
        buf.putInt(width)
        buf.putInt(height)
        buf.putInt(density)
        buf.putShort(fps.toShort())
        buf.putShort(bitrateMbps.toShort())
        return buf.array()
    }

    companion object {
        const val PROTOCOL_VERSION = 1
    }
}

object TouchAction {
    const val DOWN = 0
    const val MOVE = 1
    const val UP = 2
    const val HOVER = 3
}

object TouchTool {
    const val FINGER = 0
    const val STYLUS = 1
    const val ERASER = 2
}

object GestureKind {
    const val SCROLL = 0
    const val SECONDARY_CLICK = 1
}

object GesturePhase {
    const val BEGAN = 0
    const val CHANGED = 1
    const val ENDED = 2
    const val MOMENTUM = 3
    const val MOMENTUM_END = 4
}

object GestureMessage {
    /**
     * Body: kind u8 | phase u8 | x u16 | y u16 | dx i16 | dy i16 (LE). x/y are 0..65535 within the
     * video frame; dx/dy are finger movement in 1/65535 of the video size, positive = right/down.
     */
    fun serialize(kind: Int, phase: Int, x: Int, y: Int, dx: Int, dy: Int): ByteArray =
        ByteBuffer.allocate(10)
            .order(ByteOrder.LITTLE_ENDIAN)
            .put(kind.toByte())
            .put(phase.toByte())
            .putShort(x.toShort())
            .putShort(y.toShort())
            .putShort(dx.toShort())
            .putShort(dy.toShort())
            .array()

    fun position(fraction: Float): Int = (fraction.coerceIn(0f, 1f) * 65535f).roundToInt()

    fun delta(fraction: Float): Int = (fraction * 65535f).roundToInt().coerceIn(-32768, 32767)
}

object TouchMessage {
    /**
     * Body: action u8 | tool u8 | x u16 | y u16 | pressure u16 | tiltX i8 | tiltY i8 (LE).
     * x/y/pressure are normalized to 0..65535 within the video frame; tilt is -127..127 (optional
     * trailing fields).
     */
    fun serialize(
        action: Int,
        tool: Int,
        nx: Float,
        ny: Float,
        pressure: Float,
        tiltX: Float = 0f,
        tiltY: Float = 0f,
    ): ByteArray {
        val buf = ByteBuffer.allocate(10).order(ByteOrder.LITTLE_ENDIAN)
        buf.put(action.toByte())
        buf.put(tool.toByte())
        buf.putShort(toU16(nx))
        buf.putShort(toU16(ny))
        buf.putShort(toU16(pressure))
        buf.put(toI8(tiltX))
        buf.put(toI8(tiltY))
        return buf.array()
    }

    private fun toU16(v: Float): Short {
        val clamped = v.coerceIn(0f, 1f)
        return (clamped * 65535f).toInt().toShort()
    }

    private fun toI8(v: Float): Byte = (v.coerceIn(-1f, 1f) * 127f).toInt().toByte()
}
