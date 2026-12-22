package com.rokpolar.otter.sidecar.protocol

import java.nio.ByteBuffer
import java.nio.ByteOrder

/** MIC_START, MIC_DATA and MIC_STOP bodies, and MIC_CONTROL (docs/PROTOCOL.md). */
object MicMessages {
    private const val CODEC_PCM_S16LE = 0
    private const val DATA_HEADER_BYTES = 10
    private const val FLAGS_OFFSET = 1
    private const val DISCONTINUITY = 1

    fun start(streamId: Int, channels: Int, sampleRate: Int, frameSamples: Int): ByteArray =
        ByteBuffer.allocate(11)
            .order(ByteOrder.LITTLE_ENDIAN)
            .putShort(HelloMessage.PROTOCOL_VERSION.toShort())
            .put(streamId.toByte())
            .put(CODEC_PCM_S16LE.toByte())
            .put(channels.toByte())
            .putInt(sampleRate)
            .putShort(frameSamples.toShort())
            .array()

    /** [pcm] is copied: 16-bit little-endian samples, as many as START announced. */
    fun data(streamId: Int, ptsMicros: Long, pcm: ByteArray): ByteArray =
        ByteBuffer.allocate(DATA_HEADER_BYTES + pcm.size)
            .order(ByteOrder.LITTLE_ENDIAN)
            .put(streamId.toByte())
            .put(0)
            .putLong(ptsMicros)
            .put(pcm)
            .array()

    /** Says in a [data] body that sound is missing before it. */
    fun markDiscontinuity(data: ByteArray) {
        data[FLAGS_OFFSET] = (data[FLAGS_OFFSET].toInt() or DISCONTINUITY).toByte()
    }

    fun stop(streamId: Int, reason: MicStopReason): ByteArray =
        byteArrayOf(streamId.toByte(), reason.code.toByte())
}

/** The protocol also has 3, heat, which the microphone has no use for. */
enum class MicStopReason(val code: Int) {
    USER(0),
    PERMISSION(1),
    /** Another app took the microphone, or Android silenced it. */
    PREEMPTED(2),
    ERROR(4),
}

/** The host answers a microphone stream it was sent. It has no way to ask for one. */
data class MicControl(val streamId: Int, val kind: Kind, val value: Long) : HostMessage {
    enum class Kind(val code: Int) {
        READY(0),
        FAILED(1),
    }

    companion object {
        fun parse(buffer: ByteArray, offset: Int, length: Int): MicControl? {
            if (length < 6) return null
            val buf = ByteBuffer.wrap(buffer, offset, length).order(ByteOrder.LITTLE_ENDIAN)
            val streamId = buf.get().toInt() and 0xFF
            val code = buf.get().toInt() and 0xFF
            val kind = Kind.entries.firstOrNull { it.code == code } ?: return null
            return MicControl(streamId, kind, buf.int.toLong() and 0xFFFFFFFFL)
        }
    }
}
