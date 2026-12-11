package com.rokpolar.otter.sidecar.wifi

import com.rokpolar.otter.sidecar.protocol.HelloMessage
import com.rokpolar.otter.sidecar.protocol.ProtocolWriter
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
 * Real Kotlin/JVM tablet ↔ real Swift `WifiListener` (apple WifiJvmInteropTests): pairing,
 * reconnect, `session_ready`, then HELLO decoded by the Mac's own `readHello`.
 * Opt-in: OTTER_WIFI_MAC_HOST is the path of a test binary that runs that Swift test.
 */
class WifiMacInteropTest {
    @Test
    fun pairReconnectAndHelloWithTheSwiftHost() {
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
            val text = JSONObject(next("{\"invitation\"")).getString("invitation")
            val invitation = WifiContract.parseInvitation(text, System.currentTimeMillis() / 1000)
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
            val opened = transport.start { _, output ->
                ProtocolWriter.writePacket(0x01, HelloMessage(1, 1920, 1200, 320, 30, 8).serialize(), output)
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
            println(transcript)
        } finally {
            process.destroy()
        }
    }
}
