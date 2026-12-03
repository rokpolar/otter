package com.rokpolar.otter.sidecar.protocol

import java.io.ByteArrayInputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Test

class ProtocolTest {
    private fun frame(count: Int, length: Int, payload: ByteArray = byteArrayOf()): ByteArray =
        ByteBuffer.allocate(15 + payload.size)
            .order(ByteOrder.LITTLE_ENDIAN)
            .putLong(1000)
            .put(1)
            .putShort(count.toShort())
            .putInt(length)
            .put(payload)
            .array()

    @Test
    fun rejectsImpossibleCountBeforeAllocatingNalTables() {
        val data = frame(65535, 1)
        assertNull(FrameRef.parse(data, 0, data.size))
    }

    @Test
    fun rejectsEmptyNalAndTrailingBytes() {
        val empty = frame(1, 0)
        assertNull(FrameRef.parse(empty, 0, empty.size))
        val extra = frame(1, 1, byteArrayOf(0x65, 0x10))
        assertNull(FrameRef.parse(extra, 0, extra.size))
    }

    @Test
    fun readsNalFromNonzeroPacketOffsetWithoutCopying() {
        val body = frame(1, 2, byteArrayOf(0x65, 0x10))
        val packet = byteArrayOf(3) + body
        val parsed = requireNotNull(FrameRef.parse(packet, 1, body.size))
        assertSame(packet, parsed.payload)
        assertEquals(6, parsed.annexBSize)
        assertEquals(0x65, parsed.payload[parsed.nalOffsets[0]].toInt())
    }

    @Test
    fun readerKeepsStreamAlignedAcrossUnknownPacketTypes() {
        val wire = byteArrayOf(3, 0, 0, 0, 0x7F, 1, 2, 2, 0, 0, 0, PacketType.TOUCH.toByte(), 9)
        val reader = ProtocolReader(ByteArrayInputStream(wire))
        val unknown = reader.readPacket()!!
        assertEquals(0x7F, unknown.type)
        assertEquals(2, unknown.bodyLength)
        val touch = reader.readPacket()!!
        assertEquals(PacketType.TOUCH, touch.type)
        assertEquals(9.toByte(), touch.buffer[touch.bodyOffset])
        assertNull(reader.readPacket())
    }

    @Test
    fun hostCapsRoundTripEveryCapability() {
        for (gestures in listOf(true, false)) {
            val caps = HostCaps(HostOs.LINUX, true, true, false, true, gestures)
            val body = caps.body()
            assertEquals(caps, HostCaps.parse(body, 0, body.size))
        }
        val mac = HostCaps(HostOs.MACOS, false, true, true, true, true)
        assertEquals(mac, HostCaps.parse(mac.body(), 0, 7))
    }
}
