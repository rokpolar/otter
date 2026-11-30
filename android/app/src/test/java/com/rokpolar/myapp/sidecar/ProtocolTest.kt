package com.rokpolar.myapp.sidecar

import java.nio.ByteBuffer
import java.nio.ByteOrder
import org.junit.Assert.*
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
}
