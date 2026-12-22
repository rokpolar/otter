package com.rokpolar.otter.sidecar.camera

import java.nio.ByteBuffer
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test

class H264NalsTest {
    private fun bytes(vararg values: Int) = values.map { it.toByte() }.toByteArray()

    private fun split(vararg values: Int) = H264Nals.split(ByteBuffer.wrap(bytes(*values)))

    @Test
    fun splitsAtLongAndShortStartCodes() {
        val nals = split(0, 0, 0, 1, 0x67, 1, 2, 0, 0, 1, 0x68, 3, 0, 0, 0, 1, 0x65, 4, 0, 0, 3, 1)
        assertEquals(listOf(H264Nals.SPS, H264Nals.PPS, H264Nals.IDR), nals.map(H264Nals::type))
        assertArrayEquals(bytes(0x67, 1, 2), nals[0])
        assertArrayEquals(bytes(0x68, 3), nals[1])
        assertArrayEquals(bytes(0x65, 4, 0, 0, 3, 1), nals[2])
    }

    @Test
    fun leavesOutPaddingAndEmptyNals() {
        assertEquals(1, split(0, 0, 1, 0, 0, 1, 0x41, 7, 0, 0).size)
        assertArrayEquals(bytes(0x41, 7), split(0, 0, 1, 0x41, 7, 0, 0).single())
        assertEquals(0, split().size)
        assertEquals(0, split(1, 2, 3).size)
    }

    @Test
    fun readsOnlyBetweenPositionAndLimit() {
        val buffer = ByteBuffer.wrap(bytes(9, 9, 0, 0, 1, 0x41, 7, 9, 9))
        buffer.position(2).limit(7)
        assertArrayEquals(bytes(0x41, 7), H264Nals.split(buffer).single())
        assertEquals(2, buffer.position())
    }
}
