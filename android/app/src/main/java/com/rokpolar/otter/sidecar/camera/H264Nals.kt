package com.rokpolar.otter.sidecar.camera

import java.nio.ByteBuffer

/** Splits what the encoder writes (NALs between 00 00 01 start codes) into single NALs. */
object H264Nals {
    const val SLICE = 1
    const val IDR = 5
    const val SPS = 7
    const val PPS = 8

    fun type(nal: ByteArray): Int = nal[0].toInt() and 0x1F

    /** Copies the NALs between the buffer's position and limit. Leaves its position alone. */
    fun split(buffer: ByteBuffer): List<ByteArray> {
        val data = ByteArray(buffer.remaining())
        buffer.duplicate().get(data)
        val nals = mutableListOf<ByteArray>()
        var start = -1
        var i = 0
        while (i + 2 < data.size) {
            if (data[i] == ZERO && data[i + 1] == ZERO && data[i + 2] == ONE) {
                if (start >= 0) nals.addNal(data, start, i)
                start = i + 3
                i += 3
            } else {
                i++
            }
        }
        if (start >= 0) nals.addNal(data, start, data.size)
        return nals
    }

    private fun MutableList<ByteArray>.addNal(data: ByteArray, start: Int, limit: Int) {
        var end = limit
        // The first zero of a four-byte start code, or padding. A NAL never ends in a zero byte.
        while (end > start && data[end - 1] == ZERO) end--
        if (end > start) add(data.copyOfRange(start, end))
    }

    private const val ZERO: Byte = 0
    private const val ONE: Byte = 1
}
