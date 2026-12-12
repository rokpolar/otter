package com.rokpolar.otter.sidecar.wifi

import com.rokpolar.otter.sidecar.protocol.HelloMessage
import com.rokpolar.otter.sidecar.protocol.ProtocolWriter
import com.rokpolar.otter.sidecar.protocol.ProtocolReader
import com.rokpolar.otter.sidecar.session.WifiDestination
import com.rokpolar.otter.sidecar.transport.WifiClientTransport
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

/**
 * Real Kotlin/JVM tablet against either platform listener. Set OTTER_WIFI_MAC_HOST
 * to the Swift test binary or OTTER_WIFI_PYTHON_HOST to tests/wifi_listener_host.py.
 */
class WifiMacInteropTest {
    @Test
    fun discoverPairReconnectAndHelloWithTheSwiftHost() = exercise(false)

    @Test
    fun discoverPinPairReconnectAndHello() = exercise(true)

    @Test
    fun fiveWrongCodesInvalidatePinAndQr() = exercise(useCode = true, lockout = true)

    private fun exercise(useCode: Boolean, lockout: Boolean = false) {
        val python = System.getenv("OTTER_WIFI_PYTHON_HOST").orEmpty()
        val label = if (python.isEmpty()) "Swift Host" else "Python Host"
        val command = python.ifEmpty { System.getenv("OTTER_WIFI_MAC_HOST").orEmpty() }
        assumeTrue("set OTTER_WIFI_MAC_HOST or OTTER_WIFI_PYTHON_HOST", command.isNotEmpty())
        val process = ProcessBuilder(command).apply {
            environment()["OTTER_WIFI_SERVE"] = "1"
            if (lockout) environment()["OTTER_WIFI_LOCKOUT"] = "1"
        }.redirectErrorStream(true).start()
        try {
            val lines = process.inputStream.bufferedReader()
            val transcript = StringBuilder()
            fun next(prefix: String): String {
                while (true) {
                    val line = lines.readLine() ?: error("Host exited:\n$transcript")
                    if (!line.contains("otter-pair:") && !line.contains("pin_code")) transcript.appendLine(line)
                    if (line.startsWith(prefix)) return line
                }
            }
            val (udpPort, tcpPort) = next("otdc ").split(" ").let { it[1].toInt() to it[3].toInt() }
            val opening = JSONObject(next("{\"invitation\""))
            val text = opening.getString("invitation")
            val invitation = WifiContract.parseInvitation(text, System.currentTimeMillis() / 1000)

            // OTDC: the Kotlin prober against the host responder, unicast on loopback.
            val replies = mutableListOf<Pair<WifiContract.Discovery, java.net.InetAddress>>()
            OtdcProber(
                    targets = listOf(java.net.InetSocketAddress("127.0.0.1", udpPort)),
                    scheduleMs = listOf(0, 200),
                    listenAfterLastMs = 500,
                )
                .run { reply, source -> replies += reply to source }
            assertEquals(2, replies.size)
            val (reply, source) = replies.first()
            assertEquals(WifiContract.DiscoveryKind.REPLY, reply.kind)
            assertEquals(tcpPort, reply.tcpPort)
            assertEquals(label, reply.label)
            assertTrue(reply.pairingOpen)
            assertTrue(reply.hostHint.contentEquals(invitation.pin.copyOf(8)))
            assertEquals("127.0.0.1", source.hostAddress)
            val store = HostTrustStore(MemoryTrustFile(), FakeCipher())

            if (lockout) {
                val code = opening.getString("pin_code")
                val wrong = if (code == "000000") "000001" else "000000"
                val endpoints = listOf(WifiContract.Endpoint(source.hostAddress!!, reply.tcpPort))
                repeat(6) { attempt ->
                    val error = assertThrows(WifiFailure::class.java) {
                        WifiClient(store).pairWithCode(endpoints, reply.hostHint, if (attempt < 5) wrong else code, "Tablet")
                    }
                    assertEquals(if (attempt < 5) WifiFailure.Kind.INVALID_TOKEN else WifiFailure.Kind.EXPIRED_INVITATION, error.kind)
                }
                val spent = assertThrows(WifiFailure::class.java) { WifiClient(store).pair(invitation, "Tablet") }
                assertEquals(WifiFailure.Kind.EXPIRED_INVITATION, spent.kind)
                assertTrue(store.hosts().isEmpty())
                process.outputStream.close()
                assertTrue(process.waitFor(10, TimeUnit.SECONDS))
                assertEquals(0, process.exitValue())
                return
            }
            val saved = if (useCode) {
                WifiClient(store).pairWithCode(
                    listOf(WifiContract.Endpoint(source.hostAddress!!, reply.tcpPort)),
                    reply.hostHint, opening.getString("pin_code"), "JVM Tablet", reply.label,
                )
            } else {
                WifiClient(store).pair(invitation, "JVM Tablet")
            }
            assertTrue(saved.pin.contentEquals(invitation.pin))
            assertTrue(saved.committed)
            assertEquals(label, saved.label)
            assertEquals("event pending JVM Tablet", next("event pending"))

            val ended = CountDownLatch(1)
            val transport =
                WifiClientTransport(
                    WifiDestination(saved.pin, saved.peerId, saved.endpoints, saved.label),
                    store,
                    newClient = { WifiClient(store) },
                    locks = null,
                )
            val opened = transport.start { input, output ->
                ProtocolWriter.writePacket(0x01, HelloMessage(1, 1920, 1200, 320, 30, 8).serialize(), output)
                assertEquals(WifiContract.KNOWN_FEATURES, transport.wifiFeatures)
                val packet = checkNotNull(ProtocolReader(input).readPacket())
                assertEquals(WifiContract.PING, packet.type)
                val health = WifiHealth(transport.wifiFeatures, 0)
                val body = packet.buffer.copyOfRange(packet.bodyOffset, packet.bodyOffset + packet.bodyLength)
                health.receive(packet.type, body, 10) { type, bytes -> ProtocolWriter.writePacket(type, bytes, output) }
                repeat(7) { health.frame(it.toLong(), 100) }
                health.tick(2_000_000, 7, 0) { type, bytes ->
                    if (type == WifiContract.RECV_REPORT) ProtocolWriter.writePacket(type, bytes, output)
                }
                thread { ended.await(10, TimeUnit.SECONDS) }
            }
            assertTrue("authenticated reconnect; transcript:\n$transcript", opened)
            assertEquals(
                "outcome hello 1920x1200 fps 30 bitrate 8 tablet JVM Tablet trusted 1",
                next("outcome"),
            )
            ended.countDown()
            transport.stop()
            assertTrue(process.waitFor(20, TimeUnit.SECONDS))
            assertEquals(0, process.exitValue())
            println(transcript)
        } finally {
            process.destroy()
        }
    }
}
