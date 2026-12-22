package com.rokpolar.otter.sidecar.protocol

import java.io.DataInputStream
import java.io.EOFException
import java.io.InputStream
import java.io.OutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder

object PacketType {
    const val HELLO: Int = 0x01
    const val CONFIG: Int = 0x02
    const val FRAME: Int = 0x03
    const val TOUCH: Int = 0x04
    const val CAPS: Int = 0x10
    const val GESTURE: Int = 0x11
    /** USB-assisted Wi-Fi pairing (docs/WIFI-PROTOCOL.md), USB sessions only. */
    const val WIFI_OFFER: Int = 0x15
    const val WIFI_PROVISION: Int = 0x16
    const val WIFI_PROVISION_RESULT: Int = 0x17
    /** The tablet's camera (CameraMessages.kt), only for hosts whose CAPS has the camera bit. */
    const val CAMERA_START: Int = 0x20
    const val CAMERA_FRAME: Int = 0x21
    const val CAMERA_STOP: Int = 0x22
    const val CAMERA_CONTROL: Int = 0x23
    /** The tablet's microphone (MicMessages.kt), only for hosts whose CAPS has the microphone bit. */
    const val MIC_START: Int = 0x24
    const val MIC_DATA: Int = 0x25
    const val MIC_STOP: Int = 0x26
    const val MIC_CONTROL: Int = 0x27
}

/** A packet whose body lives in a reused buffer at [bodyOffset, bodyOffset + bodyLength). */
class Packet(val type: Int, val buffer: ByteArray, val bodyOffset: Int, val bodyLength: Int) {
    companion object {
        const val HEADER_BYTES = 5
    }
}

class ProtocolReader(input: InputStream) {
    private val dataIn = DataInputStream(input)
    // Reused across packets to avoid multi-MB/s allocation churn at 60 fps.
    private var buffer = ByteArray(INITIAL_BUFFER_BYTES)

    fun readPacket(): Packet? {
        return try {
            val length = Integer.reverseBytes(dataIn.readInt())
            if (length <= 0 || length > MAX_PACKET_BYTES) return null
            if (buffer.size < length) buffer = ByteArray(length)
            dataIn.readFully(buffer, 0, length)
            Packet(buffer[0].toInt() and 0xFF, buffer, 1, length - 1)
        } catch (_: EOFException) {
            null
        }
    }

    companion object {
        private const val INITIAL_BUFFER_BYTES = 256 * 1024
        const val MAX_PACKET_BYTES = 4 * 1024 * 1024
    }
}

object ProtocolWriter {
    fun writePacket(type: Int, body: ByteArray, output: OutputStream) {
        val packet =
            ByteBuffer.allocate(Packet.HEADER_BYTES + body.size).order(ByteOrder.LITTLE_ENDIAN)
        packet.putInt(1 + body.size)
        packet.put(type.toByte())
        packet.put(body)
        output.write(packet.array())
        output.flush()
    }
}
