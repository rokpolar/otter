package com.rokpolar.otter.sidecar.protocol

import java.io.ByteArrayInputStream
import java.io.IOException
import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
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
    fun invalidRequiredMessagesFailAndOptionalMessagesAreSkipped() {
        fun empty(type: Int) = Packet(type, byteArrayOf(), 0, 0)
        assertNull(empty(0x7F).decodeHostMessage())
        assertNull(empty(PacketType.CAPS).decodeHostMessage())
        for (type in listOf(PacketType.CONFIG, PacketType.FRAME)) {
            assertThrows(IllegalStateException::class.java) { empty(type).decodeHostMessage() }
        }
    }

    @Test
    fun convertsMultipleNalsAndConfigToAnnexB() {
        val body = frame(2, 2, byteArrayOf(0x65, 0x10, 1, 0, 0, 0, 0x41))
        val packet = Packet(PacketType.FRAME, byteArrayOf(3) + body, 1, body.size)
        val parsed = packet.decodeHostMessage() as FrameRef
        assertEquals(body.size + 5, parsed.packetBytes)
        val output = ByteBuffer.allocate(parsed.annexBSize).order(ByteOrder.LITTLE_ENDIAN)
        parsed.writeAnnexBTo(output)
        assertArrayEquals(byteArrayOf(0, 0, 0, 1, 0x65, 0x10, 0, 0, 0, 1, 0x41), output.array())

        val data = byteArrayOf(1, 0, 0x67, 1, 0, 0x68)
        val config = Packet(PacketType.CONFIG, data, 0, data.size).decodeHostMessage() as ConfigMessage
        assertArrayEquals(byteArrayOf(0, 0, 0, 1, 0x67), config.annexBSps.array())
        assertArrayEquals(byteArrayOf(0, 0, 0, 1, 0x68), config.annexBPps.array())
    }

    @Test
    fun inputFailureReachesTheSession() {
        val failure = IOException("disconnected")
        val reader = ProtocolReader(object : InputStream() {
            override fun read(): Int = throw failure
        })
        assertSame(failure, assertThrows(IOException::class.java) { reader.readPacket() })
    }

    @Test
    fun hostCapsRoundTripEveryCapability() {
        for (gestures in listOf(true, false)) {
            val caps = HostCaps(HostOs.LINUX, true, true, false, true, gestures)
            val body = caps.body()
            assertEquals(caps, HostCaps.parse(body, 0, body.size))
        }
        val camera = HostCaps(HostOs.LINUX, true, true, false, false, true, camera = true)
        assertEquals(camera, HostCaps.parse(camera.body(), 0, 7))
        val mac = HostCaps(HostOs.MACOS, false, true, true, true, true)
        assertEquals(mac, HostCaps.parse(mac.body(), 0, 7))
    }

    /** Over Wi-Fi the configuration repeats after a dropped frame; the decoder is then kept. */
    @Test
    fun aRepeatedConfigurationHasTheSameParameters() {
        val config = ConfigMessage(byteArrayOf(1, 2), byteArrayOf(3), 1920, 1200, 60)
        assertTrue(config.hasSameParameters(ConfigMessage(byteArrayOf(1, 2), byteArrayOf(3))))
        assertFalse(config.hasSameParameters(ConfigMessage(byteArrayOf(1, 9), byteArrayOf(3))))
        assertFalse(config.hasSameParameters(ConfigMessage(byteArrayOf(1, 2), byteArrayOf(4))))
    }
}
