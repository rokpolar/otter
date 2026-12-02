package com.rokpolar.otter.sidecar

import java.io.DataInputStream
import java.io.InputStream
import java.io.OutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.roundToInt

object PacketType {
    const val HELLO: Int = 0x01
    const val CONFIG: Int = 0x02
    const val FRAME: Int = 0x03
    const val TOUCH: Int = 0x04
    const val CAPS: Int = 0x10
    const val GESTURE: Int = 0x11
}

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

data class ConfigMessage(
    val sps: ByteArray,
    val pps: ByteArray,
    val width: Int? = null,
    val height: Int? = null,
    val fps: Int? = null,
) {
    companion object {
        fun parse(buffer: ByteArray, offset: Int, length: Int): ConfigMessage? {
            if (length < 4) return null
            val buf = ByteBuffer.wrap(buffer, offset, length).order(ByteOrder.LITTLE_ENDIAN)
            val spsLen = buf.short.toInt() and 0xFFFF
            if (buf.remaining() < spsLen + 2) return null
            val sps = ByteArray(spsLen)
            buf.get(sps)
            val ppsLen = buf.short.toInt() and 0xFFFF
            if (buf.remaining() < ppsLen) return null
            val pps = ByteArray(ppsLen)
            buf.get(pps)
            // The optional block is all-or-nothing (docs/PROTOCOL.md): a partial block is ignored.
            if (buf.remaining() < 10) return ConfigMessage(sps, pps)
            return ConfigMessage(sps, pps, buf.int, buf.int, buf.short.toInt() and 0xFFFF)
        }
    }
}

/**
 * A parsed FRAME packet that references NAL data in place (offsets into the shared read buffer)
 * instead of copying each NAL — the decoder copies once, directly into the codec input buffer. Only
 * valid until the next [ProtocolReader.readPacket].
 */
class FrameRef(
    val ptsMicros: Long,
    val isKeyframe: Boolean,
    val payload: ByteArray,
    val nalOffsets: IntArray,
    val nalLengths: IntArray,
) {
    /** Total size in Annex-B form (4-byte start code per NAL). */
    val annexBSize: Int
        get() {
            var total = 0
            for (len in nalLengths) total += 4 + len
            return total
        }

    companion object {
        fun parse(buffer: ByteArray, offset: Int, length: Int): FrameRef? {
            if (length < 11) return null
            val buf = ByteBuffer.wrap(buffer, offset, length).order(ByteOrder.LITTLE_ENDIAN)
            val pts = buf.long
            val keyframe = buf.get().toInt() != 0
            val nalCount = buf.short.toInt() and 0xFFFF
            if (nalCount == 0 || nalCount > buf.remaining() / 5) return null
            val offsets = IntArray(nalCount)
            val lengths = IntArray(nalCount)
            for (i in 0 until nalCount) {
                if (buf.remaining() < 4) return null
                val nalLen = buf.int
                if (nalLen <= 0 || buf.remaining() < nalLen) return null
                offsets[i] = buf.position()
                lengths[i] = nalLen
                buf.position(buf.position() + nalLen)
            }
            if (buf.hasRemaining()) return null
            return FrameRef(pts, keyframe, buffer, offsets, lengths)
        }
    }
}

enum class HostOs { UNKNOWN, MACOS, WINDOWS, LINUX }

/** What the connected computer supports in this session (CAPS, docs/PROTOCOL.md). */
data class HostCaps(
    val os: HostOs,
    val extended: Boolean,
    val input: Boolean,
    val pressure: Boolean,
    val tilt: Boolean,
    /** The host turns GESTURE packets into scrolling and secondary clicks. */
    val gestures: Boolean = false,
) {
    /** The CAPS body this was parsed from; parse(body()) gives back an equal value. */
    fun body(): ByteArray {
        val os =
            when (os) {
                HostOs.MACOS -> 1
                HostOs.WINDOWS -> 2
                HostOs.LINUX -> 3
                HostOs.UNKNOWN -> 0
            }
        val flags =
            listOf(extended, input, pressure, tilt, gestures).foldIndexed(0) { bit, acc, on ->
                if (on) acc or (1 shl bit) else acc
            }
        return ByteBuffer.allocate(7)
            .order(ByteOrder.LITTLE_ENDIAN)
            .putShort(1)
            .put(os.toByte())
            .putInt(flags)
            .array()
    }

    companion object {
        fun parse(buffer: ByteArray, offset: Int, length: Int): HostCaps? {
            if (length < 7) return null
            val buf = ByteBuffer.wrap(buffer, offset, length).order(ByteOrder.LITTLE_ENDIAN)
            if (buf.short.toInt() and 0xFFFF != 1) return null
            val os =
                when (buf.get().toInt() and 0xFF) {
                    1 -> HostOs.MACOS
                    2 -> HostOs.WINDOWS
                    3 -> HostOs.LINUX
                    else -> HostOs.UNKNOWN
                }
            val flags = buf.int
            return HostCaps(
                os,
                flags and 1 != 0,
                flags and 2 != 0,
                flags and 4 != 0,
                flags and 8 != 0,
                flags and 16 != 0,
            )
        }
    }
}

/** A packet whose body lives in a reused buffer at [bodyOffset, bodyOffset+bodyLength). */
class Packet(val type: Int, val buffer: ByteArray, val bodyOffset: Int, val bodyLength: Int)

class ProtocolReader(input: InputStream) {
    private val dataIn = DataInputStream(input)
    // Reused across packets to avoid a multi-MB/s allocation churn at 60 fps.
    private var buffer = ByteArray(256 * 1024)

    fun readPacket(): Packet? {
        return try {
            val length = Integer.reverseBytes(dataIn.readInt())
            if (length <= 0 || length > 4 * 1024 * 1024) return null
            if (buffer.size < length) buffer = ByteArray(length)
            dataIn.readFully(buffer, 0, length)
            Packet(buffer[0].toInt() and 0xFF, buffer, 1, length - 1)
        } catch (_: Exception) {
            null
        }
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

object ProtocolWriter {
    fun writePacket(type: Int, body: ByteArray, output: OutputStream) {
        val packet = ByteBuffer.allocate(5 + body.size).order(ByteOrder.LITTLE_ENDIAN)
        packet.putInt(1 + body.size)
        packet.put(type.toByte())
        packet.put(body)
        output.write(packet.array())
        output.flush()
    }
}
