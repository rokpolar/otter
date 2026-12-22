package com.rokpolar.otter.sidecar.camera

import com.rokpolar.otter.sidecar.input.UplinkWriter
import com.rokpolar.otter.sidecar.protocol.CameraControl
import com.rokpolar.otter.sidecar.protocol.CameraFacing
import com.rokpolar.otter.sidecar.protocol.CameraStopReason
import com.rokpolar.otter.sidecar.protocol.PacketType
import com.rokpolar.otter.sidecar.protocol.ProtocolReader
import java.io.PipedInputStream
import java.io.PipedOutputStream
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CameraControllerTest {
    private class FakePipeline(val facing: CameraFacing, val listener: CameraPipeline.Listener) : CameraPipeline {
        val log = mutableListOf<String>()
        var closed = false

        override fun requestIdr() {
            log += "idr"
        }

        override fun capBitrate(kbps: Int) {
            log += "$kbps kbps"
        }

        override fun limitFps(fps: Int) {
            log += "$fps fps"
        }

        override fun close() {
            closed = true
        }

        fun describe() = listener.onFormat(byteArrayOf(0x67, 1), byteArrayOf(0x68, 1), 1280, 720, 30)

        fun frame(idr: Boolean = true) =
            listener.onFrame(idr, 1, listOf(byteArrayOf(if (idr) 0x65 else 0x41, 1)))
    }

    private class FakeSource : CameraSource {
        val opened = mutableListOf<FakePipeline>()
        var heat = 0
        var watcher: ((Int) -> Unit)? = null

        override fun facings() = listOf(CameraFacing.FRONT, CameraFacing.BACK)

        override fun open(facing: CameraFacing, listener: CameraPipeline.Listener): CameraPipeline {
            assertTrue("two cameras open", opened.all { it.closed })
            return FakePipeline(facing, listener).also { opened += it }
        }

        override fun whenReleased(block: () -> Unit) = block()

        override fun watchHeat(changed: (Int) -> Unit): AutoCloseable {
            watcher = changed
            changed(heat)
            return AutoCloseable { watcher = null }
        }
    }

    private val source = FakeSource()
    private val states = mutableListOf<CameraState>()
    private val camera = CameraController(source, { it() }, { states += it })
    private val received = PipedInputStream(1 shl 16)
    private val uplink = UplinkWriter(PipedOutputStream(received))
    private val reader = ProtocolReader(received)

    @After
    fun stop() = uplink.stop()

    /** Type, stream and, for STOP, the reason. */
    private fun packet(): List<Int> {
        val packet = requireNotNull(reader.readPacket())
        val body = packet.buffer.copyOfRange(packet.bodyOffset, packet.bodyOffset + packet.bodyLength)
        val stream = body[if (packet.type == PacketType.CAMERA_START) 2 else 0].toInt() and 0xFF
        return if (packet.type == PacketType.CAMERA_STOP) listOf(packet.type, stream, body[1].toInt())
        else listOf(packet.type, stream)
    }

    private fun answer(kind: CameraControl.Kind, value: Long = 0, stream: Int = 1) =
        camera.onControl(CameraControl(stream, kind, value))

    @Test
    fun nothingButStartOpensTheCamera() {
        CameraControl.Kind.entries.forEach { answer(it) }
        camera.stop()
        assertTrue(source.opened.isEmpty())
        assertTrue(states.isEmpty())
        assertEquals(CameraState(), camera.state)
    }

    @Test
    fun startsSendsAndStops() {
        camera.start(CameraFacing.FRONT, uplink)
        assertEquals(CameraState(CameraState.Phase.STARTING, CameraFacing.FRONT), camera.state)
        val pipeline = source.opened.single()
        pipeline.describe()
        assertEquals(listOf(PacketType.CAMERA_START, 1), packet())
        pipeline.frame()
        assertEquals(listOf(PacketType.CAMERA_FRAME, 1), packet())
        answer(CameraControl.Kind.READY)
        assertEquals(CameraState(CameraState.Phase.ON, CameraFacing.FRONT), camera.state)

        camera.stop()
        assertTrue(pipeline.closed)
        assertEquals(CameraState(), camera.state)
        assertEquals(null, source.watcher)
        assertEquals(listOf(PacketType.CAMERA_STOP, 1, 0), packet())
    }

    @Test
    fun capturingStopsAlsoWhenNothingCanBeSent() {
        camera.start(CameraFacing.FRONT, uplink)
        uplink.stop()
        camera.stop()
        assertTrue(source.opened.single().closed)
        assertFalse(camera.state.inUse)
    }

    @Test
    fun aConnectionThatEndedStopsTheCamera() {
        camera.start(CameraFacing.FRONT, uplink)
        source.opened.single().describe()
        uplink.stop()
        source.opened.single().frame()
        assertTrue(source.opened.single().closed)
        assertEquals(CameraState(), camera.state)
    }

    @Test
    fun switchingEndsTheOldStreamFirst() {
        camera.start(CameraFacing.FRONT, uplink)
        val front = source.opened.single()
        front.describe()
        assertEquals(listOf(PacketType.CAMERA_START, 1), packet())
        camera.start(CameraFacing.BACK, uplink)
        assertTrue(front.closed)
        assertEquals(listOf(PacketType.CAMERA_STOP, 1, 0), packet())

        // Late callbacks of the front camera change nothing.
        front.frame()
        front.describe()
        front.listener.onEnded(CameraStopReason.ERROR)
        answer(CameraControl.Kind.FAILED, stream = 1)
        assertEquals(CameraState(CameraState.Phase.STARTING, CameraFacing.BACK), camera.state)
        assertFalse(source.opened.last().closed)

        source.opened.last().describe()
        assertEquals(listOf(PacketType.CAMERA_START, 2), packet())
        answer(CameraControl.Kind.READY, stream = 2)
        assertEquals(CameraState(CameraState.Phase.ON, CameraFacing.BACK), camera.state)
    }

    @Test
    fun followsTheComputer() {
        camera.start(CameraFacing.BACK, uplink)
        val pipeline = source.opened.single()
        pipeline.log.clear()
        answer(CameraControl.Kind.REQUEST_IDR)
        answer(CameraControl.Kind.BITRATE_CAP, 1500)
        answer(CameraControl.Kind.BITRATE_CAP, 0xFFFFFFFF)
        answer(CameraControl.Kind.BITRATE_CAP, 0)
        answer(CameraControl.Kind.REQUEST_IDR, stream = 9)
        assertEquals(listOf("idr", "1500 kbps", "3000 kbps", "300 kbps"), pipeline.log)
        answer(CameraControl.Kind.FAILED, 2)
        assertTrue(pipeline.closed)
        assertEquals(CameraState.Problem.COMPUTER, camera.state.problem)
    }

    @Test
    fun heatSlowsAndThenStopsTheCamera() {
        camera.start(CameraFacing.BACK, uplink)
        val pipeline = source.opened.single()
        pipeline.describe()
        packet()
        source.watcher!!(2)
        source.watcher!!(1)
        assertEquals(listOf("30 fps", "15 fps", "30 fps"), pipeline.log)
        source.watcher!!(3)
        assertTrue(pipeline.closed)
        assertEquals(CameraState(problem = CameraState.Problem.HOT), camera.state)
        assertEquals(listOf(PacketType.CAMERA_STOP, 1, 3), packet())
    }

    @Test
    fun aTabletThatIsAlreadyHotDoesNotStart() {
        source.heat = 4
        camera.start(CameraFacing.BACK, uplink)
        assertTrue(source.opened.single().closed)
        assertEquals(CameraState.Problem.HOT, camera.state.problem)
    }

    @Test
    fun saysWhyTheCameraEnded() {
        val reasons =
            mapOf(
                CameraStopReason.PERMISSION to CameraState.Problem.NO_PERMISSION,
                CameraStopReason.PREEMPTED to CameraState.Problem.TAKEN,
                CameraStopReason.ERROR to CameraState.Problem.FAILED,
            )
        for ((reason, problem) in reasons) {
            camera.start(CameraFacing.FRONT, uplink)
            source.opened.last().describe()
            packet()
            source.opened.last().listener.onEnded(reason)
            assertTrue(source.opened.last().closed)
            assertEquals(problem, camera.state.problem)
            assertEquals(reason.code, packet()[2])
        }
        camera.stop()
        assertEquals(CameraState(), camera.state)
    }

    @Test
    fun streamNumbersStartOverAfter255() {
        repeat(256) { camera.start(CameraFacing.FRONT, uplink) }
        camera.stop()
        camera.start(CameraFacing.FRONT, uplink)
        source.opened.last().describe()
        while (true) {
            val packet = packet()
            if (packet[0] == PacketType.CAMERA_START) {
                assertEquals(1, packet[1])
                return
            }
        }
    }
}
