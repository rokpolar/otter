package com.rokpolar.otter.sidecar.protocol

import java.nio.ByteBuffer
import java.nio.ByteOrder

private val ANNEX_B_START_CODE = byteArrayOf(0, 0, 0, 1)

sealed interface HostMessage

fun Packet.decodeHostMessage(): HostMessage? =
    when (type) {
        PacketType.CONFIG ->
            ConfigMessage.parse(buffer, bodyOffset, bodyLength)
                ?: error("Invalid video configuration")
        PacketType.FRAME ->
            FrameRef.parse(buffer, bodyOffset, bodyLength) ?: error("Invalid video frame")
        PacketType.CAPS -> HostCaps.parse(buffer, bodyOffset, bodyLength)
        PacketType.CAMERA_CONTROL -> CameraControl.parse(buffer, bodyOffset, bodyLength)
        PacketType.MIC_CONTROL -> MicControl.parse(buffer, bodyOffset, bodyLength)
        else -> null
    }

data class ConfigMessage(
    val sps: ByteArray,
    val pps: ByteArray,
    val width: Int? = null,
    val height: Int? = null,
    val fps: Int? = null,
) : HostMessage {
    val annexBSps: ByteBuffer get() = ByteBuffer.wrap(ANNEX_B_START_CODE + sps)
    val annexBPps: ByteBuffer get() = ByteBuffer.wrap(ANNEX_B_START_CODE + pps)

    /** A decoder set up for [other] can go on with this one. */
    fun hasSameParameters(other: ConfigMessage): Boolean =
        sps.contentEquals(other.sps) && pps.contentEquals(other.pps)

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
class FrameRef private constructor(
    val ptsMicros: Long,
    val isKeyframe: Boolean,
    val payload: ByteArray,
    val nalOffsets: IntArray,
    val nalLengths: IntArray,
    private val bodyLength: Int,
) : HostMessage {
    val annexBSize: Int get() = bodyLength - HEADER_BYTES
    val packetBytes: Int get() = bodyLength + Packet.HEADER_BYTES

    fun writeAnnexBTo(destination: ByteBuffer) {
        for (i in nalOffsets.indices) {
            destination.put(ANNEX_B_START_CODE)
            destination.put(payload, nalOffsets[i], nalLengths[i])
        }
    }

    companion object {
        private const val HEADER_BYTES = 11

        fun parse(buffer: ByteArray, offset: Int, length: Int): FrameRef? {
            if (length < HEADER_BYTES) return null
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
            return FrameRef(pts, keyframe, buffer, offsets, lengths, length)
        }
    }
}

enum class HostOs(val code: Int) {
    UNKNOWN(0),
    MACOS(1),
    WINDOWS(2),
    LINUX(3),
}

/** What the connected computer supports in this session (CAPS, docs/PROTOCOL.md). */
data class HostCaps(
    val os: HostOs,
    val extended: Boolean,
    val input: Boolean,
    val pressure: Boolean,
    val tilt: Boolean,
    /** The host turns GESTURE packets into scrolling and secondary clicks. */
    val gestures: Boolean = false,
    /** The host offers USB-assisted Wi-Fi pairing (docs/WIFI-PROTOCOL.md); USB sessions only. */
    val wifiPairing: Boolean = false,
    /** The host has a virtual camera ready for this tablet's camera. */
    val camera: Boolean = false,
    /** The host has a virtual microphone ready for this tablet's microphone. */
    val mic: Boolean = false,
) : HostMessage {
    /** The CAPS body this was parsed from; parse(body()) gives back an equal value. */
    fun body(): ByteArray {
        var flags = 0
        if (extended) flags = flags or EXTENDED
        if (input) flags = flags or INPUT
        if (pressure) flags = flags or PRESSURE
        if (tilt) flags = flags or TILT
        if (gestures) flags = flags or GESTURES
        if (wifiPairing) flags = flags or WIFI_PAIRING
        if (camera) flags = flags or CAMERA
        if (mic) flags = flags or MIC
        return ByteBuffer.allocate(7)
            .order(ByteOrder.LITTLE_ENDIAN)
            .putShort(HelloMessage.PROTOCOL_VERSION.toShort())
            .put(os.code.toByte())
            .putInt(flags)
            .array()
    }

    companion object {
        private const val EXTENDED = 1
        private const val INPUT = 2
        private const val PRESSURE = 4
        private const val TILT = 8
        private const val GESTURES = 16
        private const val WIFI_PAIRING = 32
        private const val CAMERA = 64
        private const val MIC = 128

        fun parse(buffer: ByteArray, offset: Int, length: Int): HostCaps? {
            if (length < 7) return null
            val buf = ByteBuffer.wrap(buffer, offset, length).order(ByteOrder.LITTLE_ENDIAN)
            if (buf.short.toInt() and 0xFFFF != HelloMessage.PROTOCOL_VERSION) return null
            val osCode = buf.get().toInt() and 0xFF
            val os = HostOs.entries.firstOrNull { it.code == osCode } ?: HostOs.UNKNOWN
            val flags = buf.int
            return HostCaps(
                os,
                flags and EXTENDED != 0,
                flags and INPUT != 0,
                flags and PRESSURE != 0,
                flags and TILT != 0,
                flags and GESTURES != 0,
                flags and WIFI_PAIRING != 0,
                flags and CAMERA != 0,
                flags and MIC != 0,
            )
        }
    }
}
