package com.rokpolar.otter.sidecar.protocol

import java.io.ByteArrayInputStream
import java.io.File
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Shared protocol v1 vectors (protocol/vectors/v1.json), also run by the Swift and Python hosts. */
class ProtocolVectorsTest {
    private val vectors = JSONObject(File(System.getProperty("otter.vectors")!!).readText())

    private fun cases(kind: String): List<JSONObject> =
        vectors.getJSONArray(kind).let { array -> List(array.length()) { array.getJSONObject(it) } }

    private fun hex(value: String): ByteArray =
        ByteArray(value.length / 2) {
            value.substring(it * 2, it * 2 + 2).toInt(16).toByte()
        }

    private fun JSONObject.intOrNull(key: String): Int? = if (isNull(key)) null else getInt(key)

    @Test
    fun readerFramesPackets() {
        for (case in cases("packets")) {
            val name = case.getString("name")
            val wire = hex(case.getString("stream")) + ByteArray(case.optInt("padZeros"))
            val reader = ProtocolReader(ByteArrayInputStream(wire))
            val expect = case.getJSONArray("expect")
            for (i in 0 until expect.length()) {
                val want = expect.getJSONObject(i)
                val packet = requireNotNull(reader.readPacket()) { name }
                assertEquals(name, want.getInt("type"), packet.type)
                assertEquals(name, want.getInt("bodyLength"), packet.bodyLength)
            }
            assertNull(name, reader.readPacket())
        }
    }

    @Test
    fun parsesConfig() {
        for (case in cases("config")) {
            val name = case.getString("name")
            val body = hex(case.getString("body"))
            val parsed = ConfigMessage.parse(byteArrayOf(2) + body, 1, body.size)
            if (case.isNull("expect")) {
                assertNull(name, parsed)
                continue
            }
            val want = case.getJSONObject("expect")
            requireNotNull(parsed) { name }
            assertArrayEquals(name, hex(want.getString("sps")), parsed.sps)
            assertArrayEquals(name, hex(want.getString("pps")), parsed.pps)
            assertEquals(name, want.intOrNull("width"), parsed.width)
            assertEquals(name, want.intOrNull("height"), parsed.height)
            assertEquals(name, want.intOrNull("fps"), parsed.fps)
        }
    }

    @Test
    fun parsesFrame() {
        for (case in cases("frame")) {
            val name = case.getString("name")
            val body = hex(case.getString("body"))
            val parsed = FrameRef.parse(byteArrayOf(3) + body, 1, body.size)
            if (case.isNull("expect")) {
                assertNull(name, parsed)
                continue
            }
            val want = case.getJSONObject("expect")
            requireNotNull(parsed) { name }
            assertEquals(name, want.getLong("pts"), parsed.ptsMicros)
            assertEquals(name, want.getBoolean("keyframe"), parsed.isKeyframe)
            val nals: JSONArray = want.getJSONArray("nals")
            assertEquals(name, nals.length(), parsed.nalLengths.size)
            for (i in 0 until nals.length()) {
                val start = parsed.nalOffsets[i]
                val nal = parsed.payload.copyOfRange(start, start + parsed.nalLengths[i])
                assertArrayEquals(name, hex(nals.getString(i)), nal)
            }
        }
    }

    @Test
    fun parsesCaps() {
        for (case in cases("caps")) {
            val name = case.getString("name")
            val body = hex(case.getString("body"))
            val parsed = HostCaps.parse(byteArrayOf(0x10) + body, 1, body.size)
            if (case.isNull("expect")) {
                assertNull(name, parsed)
                continue
            }
            val want = case.getJSONObject("expect")
            val os =
                listOf(HostOs.UNKNOWN, HostOs.MACOS, HostOs.WINDOWS, HostOs.LINUX)[
                    want.getInt("os")]
            val expected =
                HostCaps(
                    os,
                    want.getBoolean("extended"),
                    want.getBoolean("input"),
                    want.getBoolean("pressure"),
                    want.getBoolean("tilt"),
                    want.getBoolean("gestures"),
                    want.optBoolean("wifiPairing"),
                    want.getBoolean("camera"),
                    want.getBoolean("mic"),
                )
            assertEquals(name, expected, parsed)
        }
    }

    private fun check(kind: String, serialize: (JSONObject) -> ByteArray) {
        val canonical = cases(kind).filter { it.optBoolean("canonical") }
        assertTrue(kind, canonical.isNotEmpty())
        for (case in canonical) {
            val body = serialize(case.getJSONObject("expect"))
            assertArrayEquals(case.getString("name"), hex(case.getString("body")), body)
        }
    }

    @Test
    fun serializesCanonicalMicPackets() {
        check("micStart") { want ->
            MicMessages.start(
                want.getInt("streamId"),
                want.getInt("channels"),
                want.getInt("sampleRate"),
                want.getInt("frameSamples"),
            )
        }
        check("micData") { want ->
            MicMessages.data(want.getInt("streamId"), want.getLong("pts"), hex(want.getString("payload")))
                .also { if (want.getBoolean("discontinuity")) MicMessages.markDiscontinuity(it) }
        }
        check("micStop") { want ->
            val reason = MicStopReason.entries.first { it.code == want.getInt("reason") }
            MicMessages.stop(want.getInt("streamId"), reason)
        }
    }

    @Test
    fun parsesMicControl() {
        for (case in cases("micControl")) {
            val name = case.getString("name")
            val body = hex(case.getString("body"))
            val packet = Packet(PacketType.MIC_CONTROL, byteArrayOf(0x27) + body, 1, body.size)
            val parsed = packet.decodeHostMessage() as MicControl?
            if (case.isNull("expect")) {
                assertNull(name, parsed)
                continue
            }
            val want = case.getJSONObject("expect")
            requireNotNull(parsed) { name }
            assertEquals(name, want.getInt("streamId"), parsed.streamId)
            assertEquals(name, want.getInt("kind"), parsed.kind.code)
            assertEquals(name, want.getLong("value"), parsed.value)
        }
    }

    @Test
    fun serializesCanonicalCameraPackets() {
        check("cameraStart") { want ->
            CameraMessages.start(
                want.getInt("streamId"),
                CameraFacing.entries.first { it.code == want.getInt("facing") },
                want.getInt("fps"),
                want.getInt("width"),
                want.getInt("height"),
                hex(want.getString("sps")),
                hex(want.getString("pps")),
            )
        }
        check("cameraFrame") { want ->
            val nals = want.getJSONArray("nals")
            CameraMessages.frame(
                want.getInt("streamId"),
                want.getBoolean("idr"),
                want.getLong("pts"),
                List(nals.length()) { hex(nals.getString(it)) },
            )
        }
        check("cameraStop") { want ->
            val reason = CameraStopReason.entries.first { it.code == want.getInt("reason") }
            CameraMessages.stop(want.getInt("streamId"), reason)
        }
    }

    @Test
    fun parsesCameraControl() {
        for (case in cases("cameraControl")) {
            val name = case.getString("name")
            val body = hex(case.getString("body"))
            val packet = Packet(PacketType.CAMERA_CONTROL, byteArrayOf(0x23) + body, 1, body.size)
            val parsed = packet.decodeHostMessage() as CameraControl?
            if (case.isNull("expect")) {
                assertNull(name, parsed)
                continue
            }
            val want = case.getJSONObject("expect")
            requireNotNull(parsed) { name }
            assertEquals(name, want.getInt("streamId"), parsed.streamId)
            assertEquals(name, want.getInt("kind"), parsed.kind.code)
            assertEquals(name, want.getLong("value"), parsed.value)
        }
    }

    @Test
    fun serializesCanonicalGesture() {
        val canonical = cases("gesture").filter { it.optBoolean("canonical") }
        assertTrue(canonical.isNotEmpty())
        for (case in canonical) {
            val want = case.getJSONObject("expect")
            val body =
                GestureMessage.serialize(
                    want.getInt("kind"),
                    want.getInt("phase"),
                    want.getInt("x"),
                    want.getInt("y"),
                    want.getInt("dx"),
                    want.getInt("dy"),
                )
            assertArrayEquals(case.getString("name"), hex(case.getString("body")), body)
        }
    }

    @Test
    fun serializesCanonicalHello() {
        for (case in cases("hello").filter { it.optBoolean("canonical") }) {
            val want = case.getJSONObject("expect")
            val hello =
                HelloMessage(
                    HelloMessage.PROTOCOL_VERSION,
                    want.getInt("width"),
                    want.getInt("height"),
                    want.getInt("density"),
                    want.getInt("fps"),
                    want.getInt("bitrate"),
                )
            assertArrayEquals(
                case.getString("name"),
                hex(case.getString("body")),
                hello.serialize(),
            )
        }
    }
}
