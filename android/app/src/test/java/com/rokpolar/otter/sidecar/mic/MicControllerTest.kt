package com.rokpolar.otter.sidecar.mic

import com.rokpolar.otter.sidecar.input.UplinkWriter
import com.rokpolar.otter.sidecar.protocol.MicControl
import com.rokpolar.otter.sidecar.protocol.MicStopReason
import com.rokpolar.otter.sidecar.protocol.PacketType
import com.rokpolar.otter.sidecar.protocol.ProtocolReader
import java.io.PipedInputStream
import java.io.PipedOutputStream
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MicControllerTest {
    private class FakeCapture(val listener: MicCapture.Listener) : MicCapture {
        var closed = false

        override fun close() {
            closed = true
        }

        fun sound() = listener.onSound(1, ByteArray(MicController.FRAME_BYTES))
    }

    private class FakeSource : MicSource {
        val opened = mutableListOf<FakeCapture>()
        override val available = true

        override fun open(listener: MicCapture.Listener): MicCapture {
            assertTrue("recording twice at once", opened.all { it.closed })
            return FakeCapture(listener).also { opened += it }
        }
    }

    private val source = FakeSource()
    private val states = mutableListOf<MicState>()
    private val mic = MicController(source, { it() }, { states += it })
    private val received = PipedInputStream(1 shl 16)
    private val uplink = UplinkWriter(PipedOutputStream(received))
    private val reader = ProtocolReader(received)

    @After
    fun stop() = uplink.stop()

    /** Type, stream and, for STOP, the reason. */
    private fun packet(): List<Int> {
        val packet = requireNotNull(reader.readPacket())
        val body = packet.buffer.copyOfRange(packet.bodyOffset, packet.bodyOffset + packet.bodyLength)
        val stream = body[if (packet.type == PacketType.MIC_START) 2 else 0].toInt() and 0xFF
        return if (packet.type == PacketType.MIC_STOP) listOf(packet.type, stream, body[1].toInt())
        else listOf(packet.type, stream)
    }

    private fun answer(kind: MicControl.Kind, stream: Int = 1) = mic.onControl(MicControl(stream, kind, 0))

    @Test
    fun nothingButStartOpensTheMicrophone() {
        MicControl.Kind.entries.forEach { answer(it) }
        mic.stop()
        assertTrue(source.opened.isEmpty())
        assertTrue(states.isEmpty())
        assertEquals(MicState(), mic.state)
    }

    @Test
    fun startsSendsAndStops() {
        mic.start(uplink)
        assertEquals(MicState(MicState.Phase.STARTING), mic.state)
        val capture = source.opened.single()
        capture.listener.onStarted()
        assertEquals(listOf(PacketType.MIC_START, 1), packet())
        capture.sound()
        assertEquals(listOf(PacketType.MIC_DATA, 1), packet())
        answer(MicControl.Kind.READY)
        assertEquals(MicState(MicState.Phase.ON), mic.state)

        mic.stop()
        assertTrue(capture.closed)
        assertEquals(MicState(), mic.state)
        assertEquals(listOf(PacketType.MIC_STOP, 1, 0), packet())
    }

    @Test
    fun recordingStopsAlsoWhenNothingCanBeSent() {
        mic.start(uplink)
        uplink.stop()
        mic.stop()
        assertTrue(source.opened.single().closed)
        assertFalse(mic.state.inUse)
    }

    @Test
    fun aConnectionThatEndedStopsTheMicrophone() {
        mic.start(uplink)
        source.opened.single().listener.onStarted()
        uplink.stop()
        source.opened.single().sound()
        assertTrue(source.opened.single().closed)
        assertEquals(MicState(), mic.state)
    }

    @Test
    fun theNextStreamIgnoresTheOneBefore() {
        mic.start(uplink)
        val first = source.opened.single()
        first.listener.onStarted()
        assertEquals(listOf(PacketType.MIC_START, 1), packet())
        mic.stop()
        assertEquals(listOf(PacketType.MIC_STOP, 1, 0), packet())
        mic.start(uplink)

        first.sound()
        first.listener.onStarted()
        first.listener.onEnded(MicStopReason.ERROR)
        answer(MicControl.Kind.FAILED, stream = 1)
        answer(MicControl.Kind.READY, stream = 1)
        assertEquals(MicState(MicState.Phase.STARTING), mic.state)
        assertFalse(source.opened.last().closed)

        source.opened.last().listener.onStarted()
        assertEquals(listOf(PacketType.MIC_START, 2), packet())
        answer(MicControl.Kind.READY, stream = 2)
        assertEquals(MicState(MicState.Phase.ON), mic.state)
    }

    @Test
    fun aComputerThatCannotUseItTurnsItOff() {
        mic.start(uplink)
        answer(MicControl.Kind.FAILED)
        assertTrue(source.opened.single().closed)
        assertEquals(MicState(problem = MicState.Problem.COMPUTER), mic.state)
    }

    @Test
    fun saysWhyTheMicrophoneEnded() {
        val reasons =
            mapOf(
                MicStopReason.PERMISSION to MicState.Problem.NO_PERMISSION,
                MicStopReason.PREEMPTED to MicState.Problem.TAKEN,
                MicStopReason.ERROR to MicState.Problem.FAILED,
            )
        for ((reason, problem) in reasons) {
            mic.start(uplink)
            source.opened.last().listener.onStarted()
            packet()
            source.opened.last().listener.onEnded(reason)
            assertTrue(source.opened.last().closed)
            assertEquals(problem, mic.state.problem)
            assertEquals(reason.code, packet()[2])
        }
        mic.stop()
        assertEquals(MicState(), mic.state)
    }

    @Test
    fun streamNumbersStartOverAfter255() {
        repeat(256) { mic.start(uplink) }
        mic.stop()
        mic.start(uplink)
        source.opened.last().listener.onStarted()
        while (true) {
            val packet = packet()
            if (packet[0] == PacketType.MIC_START) {
                assertEquals(1, packet[1])
                return
            }
        }
    }
}
