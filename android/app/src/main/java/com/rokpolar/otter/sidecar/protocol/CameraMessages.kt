package com.rokpolar.otter.sidecar.protocol

import java.nio.ByteBuffer
import java.nio.ByteOrder

/** CAMERA_START, CAMERA_FRAME and CAMERA_STOP bodies, and CAMERA_CONTROL (docs/PROTOCOL.md). */
object CameraMessages {
    /** The host refuses larger packets: the type byte and the body. */
    const val MAX_PACKET_BYTES = 512 * 1024
    private const val CODEC_H264 = 0
    private const val FRAME_HEADER_BYTES = 12

    fun start(
        streamId: Int,
        facing: CameraFacing,
        fps: Int,
        width: Int,
        height: Int,
        sps: ByteArray,
        pps: ByteArray,
    ): ByteArray =
        ByteBuffer.allocate(14 + sps.size + pps.size)
            .order(ByteOrder.LITTLE_ENDIAN)
            .putShort(HelloMessage.PROTOCOL_VERSION.toShort())
            .put(streamId.toByte())
            .put(CODEC_H264.toByte())
            .put(facing.code.toByte())
            .put(fps.toByte())
            .putShort(width.toShort())
            .putShort(height.toShort())
            .putShort(sps.size.toShort())
            .put(sps)
            .putShort(pps.size.toShort())
            .put(pps)
            .array()

    fun frame(streamId: Int, idr: Boolean, ptsMicros: Long, nals: List<ByteArray>): ByteArray {
        val buffer =
            ByteBuffer.allocate(FRAME_HEADER_BYTES + nals.sumOf { 4 + it.size })
                .order(ByteOrder.LITTLE_ENDIAN)
                .put(streamId.toByte())
                .put((if (idr) 1 else 0).toByte())
                .putLong(ptsMicros)
                .putShort(nals.size.toShort())
        for (nal in nals) buffer.putInt(nal.size).put(nal)
        return buffer.array()
    }

    fun stop(streamId: Int, reason: CameraStopReason): ByteArray =
        byteArrayOf(streamId.toByte(), reason.code.toByte())
}

enum class CameraFacing(val code: Int) {
    FRONT(0),
    BACK(1),
    EXTERNAL(2),
}

enum class CameraStopReason(val code: Int) {
    USER(0),
    PERMISSION(1),
    /** Another app took the camera. */
    PREEMPTED(2),
    THERMAL(3),
    ERROR(4),
}

/** The host answers a camera stream it was sent. It has no way to ask for one. */
data class CameraControl(val streamId: Int, val kind: Kind, val value: Long) : HostMessage {
    enum class Kind(val code: Int) {
        READY(0),
        FAILED(1),
        REQUEST_IDR(2),
        BITRATE_CAP(3),
    }

    companion object {
        fun parse(buffer: ByteArray, offset: Int, length: Int): CameraControl? {
            if (length < 6) return null
            val buf = ByteBuffer.wrap(buffer, offset, length).order(ByteOrder.LITTLE_ENDIAN)
            val streamId = buf.get().toInt() and 0xFF
            val code = buf.get().toInt() and 0xFF
            val kind = Kind.entries.firstOrNull { it.code == code } ?: return null
            return CameraControl(streamId, kind, buf.int.toLong() and 0xFFFFFFFFL)
        }
    }
}
