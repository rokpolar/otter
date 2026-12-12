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
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

/**
 * Real Kotlin/JVM tablet ↔ real Swift `WifiListener` (apple WifiJvmInteropTests): OTDC
 * PROBE/REPLY with the Swift responder, pairing, reconnect, `session_ready`, then HELLO decoded
 * by the Mac's own `readHello`.
 * Opt-in: OTTER_WIFI_MAC_HOST is the path of a test binary that runs that Swift test.
 */
class WifiMacInteropTest {
    @Test
    fun discoverPairReconnectAndHelloWithTheSwiftHost() {
        val command = System.getenv("OTTER_WIFI_MAC_HOST").orEmpty()
        assumeTrue("set OTTER_WIFI_MAC_HOST to run against the Swift host", command.isNotEmpty())
        val process = ProcessBuilder(command).apply { environment()["OTTER_WIFI_SERVE"] = "1" }.redirectErrorStream(true).start()
        try {
            val lines = process.inputStream.bufferedReader()
            val transcript = StringBuilder()
            fun next(prefix: String): String {
                while (true) {
                    val line = lines.readLine() ?: error("Swift host exited:\n$transcript")
                    transcript.appendLine(line)
                    if (line.startsWith(prefix)) return line
                }
            }
            val (udpPort, tcpPort) = next("otdc ").split(" ").let { it[1].toInt() to it[3].toInt() }
            val text = JSONObject(next("{\"invitation\"")).getString("invitation")
            val invitation = WifiContract.parseInvitation(text, System.currentTimeMillis() / 1000)

            // OTDC: the Kotlin prober against the Swift responder, unicast on loopback.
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
            assertEquals("Swift Host", reply.label)
            assertTrue(reply.pairingOpen)
            assertTrue(reply.hostHint.contentEquals(invitation.pin.copyOf(8)))
            assertEquals("127.0.0.1", source.hostAddress)
            val store = HostTrustStore(MemoryTrustFile(), FakeCipher())

            val saved = WifiClient(store).pair(invitation, "JVM Tablet")
            assertTrue(saved.committed)
            assertEquals("Swift Host", saved.label)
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
