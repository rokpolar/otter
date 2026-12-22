package com.rokpolar.otter.sidecar.input

import com.rokpolar.otter.sidecar.protocol.CameraMessages
import com.rokpolar.otter.sidecar.protocol.MicMessages
import com.rokpolar.otter.sidecar.protocol.PacketType
import com.rokpolar.otter.sidecar.protocol.ProtocolReader
import java.io.ByteArrayOutputStream
import java.io.OutputStream
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class UplinkWriterTest {
    /** A computer that reads nothing until [resume]. */
    private class Stalled : OutputStream() {
        val entered = CountDownLatch(1)
        val resume = CountDownLatch(1)
        private val bytes = ByteArrayOutputStream()

        override fun write(value: Int) {
            entered.countDown()
            check(resume.await(5, TimeUnit.SECONDS))
            synchronized(bytes) { bytes.write(value) }
        }

        fun packets(count: Int): List<Pair<Int, Int>> = bodies(count).map { (type, body) -> type to body[0].toInt() }

        fun bodies(count: Int): List<Pair<Int, ByteArray>> {
            resume.countDown()
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
            while (true) {
                val reader = ProtocolReader(synchronized(bytes) { bytes.toByteArray() }.inputStream())
                val read =
                    generateSequence { runCatching { reader.readPacket() }.getOrNull() }
                        .map { it.type to it.buffer.copyOfRange(it.bodyOffset, it.bodyOffset + it.bodyLength) }
                        .toList()
                if (read.size >= count) return read
                check(System.nanoTime() < deadline) { "Only got $read" }
                Thread.sleep(5)
            }
        }
    }

    private val output = Stalled()
    private val failed = AtomicBoolean()
    private val uplink = UplinkWriter(output) { failed.set(true) }

    @After
    fun stop() {
        output.resume.countDown()
        uplink.stop()
    }

    private fun control(id: Int) = uplink.enqueue(UplinkWriter.Event(PacketType.WIFI_OFFER, -1, -1, byteArrayOf(id.toByte())))

    private fun body(id: Int, size: Int = 1) = ByteArray(size).also { it[0] = id.toByte() }

    /** Something is being written and doesn't get through. */
    private fun stall() {
        control(0)
        assertTrue(output.entered.await(5, TimeUnit.SECONDS))
    }

    @Test
    fun inputGoesBeforeTheCamera() {
        stall()
        uplink.startCamera(1, body(1))
        assertEquals(CameraOffer.QUEUED, uplink.sendCameraFrame(1, true, body(2)))
        control(3)
        control(4)
        assertEquals(
            listOf(
                PacketType.WIFI_OFFER to 0,
                PacketType.WIFI_OFFER to 3,
                PacketType.WIFI_OFFER to 4,
                PacketType.CAMERA_START to 1,
                PacketType.CAMERA_FRAME to 2,
            ),
            output.packets(5),
        )
    }

    private fun sound(id: Int, stream: Int = 1) =
        uplink.sendMicData(stream, MicMessages.data(stream, id.toLong(), byteArrayOf(0, 0)))

    @Test
    fun theMicrophoneGoesAfterInputAndBeforeTheCamera() {
        stall()
        uplink.startCamera(1, body(1))
        uplink.sendCameraFrame(1, true, body(2))
        uplink.startMic(1, body(3))
        sound(1)
        sound(2)
        control(4)
        assertEquals(
            listOf(
                PacketType.WIFI_OFFER,
                PacketType.WIFI_OFFER,
                PacketType.MIC_START,
                PacketType.MIC_DATA,
                PacketType.MIC_DATA,
                PacketType.CAMERA_START,
                PacketType.CAMERA_FRAME,
            ),
            output.packets(7).map { it.first },
        )
    }

    @Test
    fun onlyTheNewest100MillisecondsOfSoundWaitAndTheGapIsMarked() {
        stall()
        uplink.startMic(1, body(9))
        repeat(5) { assertEquals(MicOffer.QUEUED, sound(it)) }
        assertEquals(MicOffer.DROPPED_OLDEST, sound(5))
        assertEquals(MicOffer.DROPPED_OLDEST, sound(6))
        val waited = output.bodies(7).drop(2).map { (_, body) -> body[2].toInt() to body[1].toInt() }
        // Number and flags: only the first one that is sent after the gap carries the mark.
        assertEquals(listOf(2 to 1, 3 to 0, 4 to 0, 5 to 0, 6 to 0), waited)
        assertEquals(MicOffer.QUEUED, sound(7))
        assertEquals(0, output.bodies(8).last().second[1].toInt())
    }

    @Test
    fun theMicrophoneNeverEndsTheConnection() {
        stall()
        uplink.startMic(1, body(1))
        repeat(1000) { sound(it) }
        repeat(1000) {
            uplink.stopMic(1, body(2))
            uplink.startMic(1, body(3))
        }
        // The whole allowance is still there for input.
        repeat(256) { control(5) }
        assertFalse(failed.get())
        control(6)
        assertTrue(failed.get())
        assertEquals(MicOffer.CLOSED, sound(1))
        assertFalse(uplink.startMic(2, body(8)))
    }

    @Test
    fun stoppingTheMicrophoneForgetsTheSoundThatWaits() {
        stall()
        uplink.startMic(1, body(1))
        sound(1)
        sound(2)
        uplink.stopMic(1, body(3))
        assertEquals(MicOffer.CLOSED, sound(3))
        assertEquals(listOf(PacketType.MIC_START to 1, PacketType.MIC_STOP to 3), output.packets(3).drop(1))
    }

    @Test
    fun soundAndStopOfAnotherMicrophoneStreamAreRefused() {
        stall()
        uplink.startMic(2, body(1))
        assertEquals(MicOffer.CLOSED, sound(1, stream = 1))
        uplink.stopMic(1, body(3))
        assertEquals(MicOffer.QUEUED, sound(4, stream = 2))
        assertEquals(listOf(PacketType.MIC_START to 1, PacketType.MIC_DATA to 2), output.packets(3).drop(1))
    }

    @Test
    fun turningTheMicrophoneOffLeavesTheCameraOn() {
        stall()
        uplink.startCamera(1, body(1))
        uplink.startMic(1, body(2))
        uplink.stopMic(1, body(3))
        assertEquals(CameraOffer.QUEUED, uplink.sendCameraFrame(1, true, body(4)))
        val types = listOf(PacketType.MIC_START, PacketType.MIC_STOP, PacketType.CAMERA_START, PacketType.CAMERA_FRAME)
        assertEquals(types, output.packets(5).drop(1).map { it.first })
    }

    @Test
    fun onlyOneFrameWaitsAndTheRestIsDroppedUpToTheNextIdr() {
        stall()
        uplink.startCamera(1, body(1))
        assertEquals(CameraOffer.DROPPED, uplink.sendCameraFrame(1, false, body(2)))
        assertEquals(CameraOffer.QUEUED, uplink.sendCameraFrame(1, true, body(3)))
        assertEquals(CameraOffer.NEEDS_IDR, uplink.sendCameraFrame(1, false, body(4)))
        assertEquals(CameraOffer.DROPPED, uplink.sendCameraFrame(1, false, body(5)))
        assertEquals(CameraOffer.QUEUED, uplink.sendCameraFrame(1, true, body(6)))
        val packets = output.packets(3)
        assertEquals(listOf(PacketType.CAMERA_START to 1, PacketType.CAMERA_FRAME to 6), packets.drop(1))
        assertEquals(CameraOffer.QUEUED, uplink.sendCameraFrame(1, false, body(7)))
        assertEquals(PacketType.CAMERA_FRAME to 7, output.packets(4).last())
    }

    @Test
    fun theCameraNeverEndsTheConnection() {
        stall()
        uplink.startCamera(1, body(1))
        repeat(1000) { uplink.sendCameraFrame(1, it % 30 == 0, body(2)) }
        repeat(1000) {
            uplink.stopCamera(1, body(3))
            uplink.startCamera(1, body(4))
        }
        // The whole allowance is still there for input.
        repeat(256) { control(5) }
        assertFalse(failed.get())
        control(6)
        assertTrue(failed.get())
        assertEquals(CameraOffer.CLOSED, uplink.sendCameraFrame(1, true, body(7)))
        assertFalse(uplink.startCamera(2, body(8)))
    }

    @Test
    fun stoppingForgetsTheFrameThatWaits() {
        stall()
        uplink.startCamera(1, body(1))
        uplink.sendCameraFrame(1, true, body(2))
        uplink.stopCamera(1, body(3))
        assertEquals(CameraOffer.CLOSED, uplink.sendCameraFrame(1, true, body(4)))
        assertEquals(listOf(PacketType.CAMERA_START to 1, PacketType.CAMERA_STOP to 3), output.packets(3).drop(1))
    }

    @Test
    fun framesAndStopOfAnotherStreamAreRefused() {
        stall()
        uplink.startCamera(2, body(1))
        assertEquals(CameraOffer.CLOSED, uplink.sendCameraFrame(1, true, body(2)))
        uplink.stopCamera(1, body(3))
        assertEquals(CameraOffer.QUEUED, uplink.sendCameraFrame(2, true, body(4)))
        assertEquals(listOf(PacketType.CAMERA_START to 1, PacketType.CAMERA_FRAME to 4), output.packets(3).drop(1))
    }

    @Test
    fun aFrameTheComputerWouldRefuseIsDropped() {
        stall()
        uplink.startCamera(1, body(1))
        val limit = CameraMessages.MAX_PACKET_BYTES - 1
        assertEquals(CameraOffer.NEEDS_IDR, uplink.sendCameraFrame(1, true, body(2, limit + 1)))
        assertEquals(CameraOffer.QUEUED, uplink.sendCameraFrame(1, true, body(3, limit)))
    }
}
