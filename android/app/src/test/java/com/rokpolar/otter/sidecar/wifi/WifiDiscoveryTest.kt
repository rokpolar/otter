package com.rokpolar.otter.sidecar.wifi

import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.RGBLuminanceSource
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.qrcode.QRCodeReader
import com.google.zxing.qrcode.QRCodeWriter
import com.rokpolar.otter.sidecar.protocol.HostCaps
import com.rokpolar.otter.sidecar.protocol.HostOs
import com.rokpolar.otter.sidecar.wifi.WifiContract.Endpoint
import com.rokpolar.otter.sidecar.wifi.WifiContract.Json
import com.rokpolar.otter.sidecar.wifi.WifiPinningTest.TestIdentity
import java.io.IOException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketAddress
import java.net.SocketTimeoutException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import javax.net.SocketFactory
import javax.net.ssl.SSLServerSocket
import javax.net.ssl.SSLSocket
import kotlin.concurrent.thread
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

private fun bytes(size: Int, value: Int = 7) = ByteArray(size) { value.toByte() }

/** `#<last-octet>` and typed addresses for a saved computer. */
class ManualAddressTest {
    private val home = Ipv4Prefix(192, 168, 1)
    private val hotspot = Ipv4Prefix(10, 42, 0)

    private fun endpoints(text: String, prefixes: List<Ipv4Prefix> = listOf(home)) =
        (ManualAddress.parse(text, prefixes) as ManualAddress.Result.Endpoints).endpoints

    private fun problem(text: String, prefixes: List<Ipv4Prefix> = listOf(home)) =
        (ManualAddress.parse(text, prefixes) as ManualAddress.Result.Invalid).problem

    @Test
    fun shorthandExpandsOnEveryLocalPrefixAtThePreferredPort() {
        assertEquals(listOf(Endpoint("192.168.1.123", 27184)), endpoints("#123"))
        assertEquals(listOf(Endpoint("192.168.1.123", 27184)), endpoints("  # 123 "))
        assertEquals(
            listOf(Endpoint("192.168.1.7", 27184), Endpoint("10.42.0.7", 27184)),
            endpoints("#7", listOf(home, hotspot)),
        )
        assertEquals(listOf(Endpoint("192.168.1.123", 27190)), endpoints("#123:27190"))
    }

    @Test
    fun fullAddressesKeepTheirPort() {
        assertEquals(listOf(Endpoint("192.168.1.50", 27184)), endpoints("192.168.1.50"))
        assertEquals(listOf(Endpoint("192.168.1.50", 40000)), endpoints("192.168.1.50:40000"))
        assertEquals(listOf(Endpoint("fd00::5", 27184)), endpoints("[fd00::5]:27184"))
        assertEquals(listOf(Endpoint("fd00::5", 27184)), endpoints("fd00::5"))
        assertEquals(listOf(Endpoint("10.0.0.2", 27184)), endpoints("10.0.0.2", emptyList()), )
    }

    @Test
    fun invalidInputIsRefused() {
        assertEquals(ManualAddress.Problem.EMPTY, problem("   "))
        for (text in listOf("#0", "#255", "#1000", "#abc", "#12:0", "#12:70000", "999.1.1.1", "1.2.3",
                "studio-mac.local", "studio-mac.local:27184", "1.2.3.4:0", "1.2.3.4:65536", "[fd00::5]",
                "[fe80::1%en0]:27184", "http://192.168.1.5", "192.168.1.5 27184")) {
            assertEquals(text, ManualAddress.Problem.INVALID, problem(text))
        }
        assertEquals(ManualAddress.Problem.NO_LOCAL_NETWORK, problem("#123", emptyList()))
    }

    @Test
    fun localPrefixesSkipVpnCellularAndPublicAddresses() {
        fun ip(name: String, vararg o: Int, prefix: Int = 24) =
            LocalIpv4(name, ByteArray(4) { o[it].toByte() }, prefix)
        val prefixes =
            LocalPrefixes.of(
                listOf(
                    ip("wlan0", 192, 168, 1, 40),
                    ip("wlan0", 192, 168, 1, 41),
                    ip("ap0", 10, 42, 0, 1),
                    ip("tun0", 10, 8, 0, 2),
                    ip("rmnet_data0", 10, 99, 1, 2),
                    ip("eth0", 172, 20, 5, 9, prefix = 16),
                    ip("wlan1", 100, 64, 3, 2),
                    ip("wlan2", 8, 8, 8, 8),
                )
            )
        assertEquals(listOf(Ipv4Prefix(192, 168, 1), Ipv4Prefix(10, 42, 0), Ipv4Prefix(172, 20, 5)), prefixes)
        assertEquals(
            LocalPrefixes.MAX_PREFIXES,
            LocalPrefixes.of((1..9).map { ip("wlan0", 10, it, 0, 1) }).size,
        )
    }
}

/** Tier 3: bounded, cancellable, explicit `/24` scan. */
class SubnetScannerTest {
    /** Sockets whose connect succeeds only for [open], after [delayMs]; counts concurrency. */
    private class FakeNetwork(private val open: Set<String>, private val delayMs: Long = 0) : SocketFactory() {
        val attempts = AtomicInteger()
        val active = AtomicInteger()
        val peak = AtomicInteger()
        @Volatile var timeoutSeen = 0

        override fun createSocket(): Socket =
            object : Socket() {
                override fun connect(endpoint: SocketAddress, timeout: Int) {
                    timeoutSeen = timeout
                    attempts.incrementAndGet()
                    val now = active.incrementAndGet()
                    peak.accumulateAndGet(now, ::maxOf)
                    try {
                        Thread.sleep(delayMs)
                        val host = (endpoint as InetSocketAddress).address.hostAddress
                        if (host !in open) throw SocketTimeoutException("closed")
                    } finally {
                        active.decrementAndGet()
                    }
                }
            }

        override fun createSocket(host: String?, port: Int) = throw UnsupportedOperationException()
        override fun createSocket(host: String?, port: Int, localHost: InetAddress?, localPort: Int) = throw UnsupportedOperationException()
        override fun createSocket(host: InetAddress?, port: Int) = throw UnsupportedOperationException()
        override fun createSocket(address: InetAddress?, port: Int, localAddress: InetAddress?, localPort: Int) = throw UnsupportedOperationException()
    }

    @Test
    fun targetsAreTheLocalSlash24sWithoutThisTablet() {
        val scanner = SubnetScanner()
        val targets = scanner.targets(listOf(Ipv4Prefix(192, 168, 1)), setOf("192.168.1.40"))
        assertEquals(253, targets.size)
        assertEquals("192.168.1.1", targets.first())
        assertEquals("192.168.1.254", targets.last())
        assertFalse("192.168.1.40" in targets)
        assertFalse(targets.any { it.endsWith(".0") || it.endsWith(".255") })
        val many = scanner.targets((1..9).map { Ipv4Prefix(10, it, 0) }, emptySet())
        assertEquals(LocalPrefixes.MAX_PREFIXES * 254, many.size)
    }

    @Test
    fun scanFindsOpenPortsWithBoundedConcurrencyAndTheShortTimeout() {
        val network = FakeNetwork(setOf("192.168.1.23", "192.168.1.200"), delayMs = 2)
        val found = mutableListOf<Endpoint>()
        val result =
            SubnetScanner(timeoutMs = 300, concurrency = 8, socketFactory = network)
                .scan(listOf(Ipv4Prefix(192, 168, 1)), onFound = { synchronized(found) { found += it } })
        assertEquals(setOf(Endpoint("192.168.1.23", 27184), Endpoint("192.168.1.200", 27184)), result.toSet())
        assertEquals(result.toSet(), found.toSet())
        assertEquals(254, network.attempts.get())
        assertTrue("peak ${network.peak.get()}", network.peak.get() <= 8)
        assertEquals(300, network.timeoutSeen)
    }

    @Test
    fun cancelStopsWithinOneTimeout() {
        val network = FakeNetwork(emptySet(), delayMs = 200)
        val scanner = SubnetScanner(timeoutMs = 200, concurrency = 4, socketFactory = network)
        val done = CountDownLatch(1)
        val started = System.nanoTime()
        thread {
            scanner.scan(listOf(Ipv4Prefix(192, 168, 1), Ipv4Prefix(10, 0, 0)))
            done.countDown()
        }
        Thread.sleep(250)
        scanner.cancel()
        assertTrue("scan ended", done.await(1, TimeUnit.SECONDS))
        assertTrue((System.nanoTime() - started) / 1_000_000 < 1_000)
        assertTrue("attempts ${network.attempts.get()}", network.attempts.get() < 20)
    }

    @Test
    fun scanReachesARealLoopbackListener() {
        ServerSocket(0, 50, InetAddress.getLoopbackAddress()).use { server ->
            thread(isDaemon = true) { runCatching { while (true) server.accept().close() } }
            val scanner = SubnetScanner(port = server.localPort, timeoutMs = 200, concurrency = 32)
            // One prefix, all but .1 excluded, so the test never waits on 253 silent addresses.
            val others = (2..254).map { "127.0.0.$it" }.toSet()
            assertEquals(
                listOf(Endpoint("127.0.0.1", server.localPort)),
                scanner.scan(listOf(Ipv4Prefix(127, 0, 0)), others),
            )
        }
    }
}

/** Reading a computer's pin without sending it anything. */
class PinProbeTest {
    @Test
    fun readsThePinAndSendsNoApplicationData() {
        val identity = TestIdentity()
        val server =
            identity.serverContext().serverSocketFactory.createServerSocket(0, 4, InetAddress.getLoopbackAddress())
                as SSLServerSocket
        server.enabledProtocols = arrayOf("TLSv1.3")
        val received = AtomicInteger(-2)
        val served = thread {
            runCatching {
                (server.accept() as SSLSocket).use {
                    it.soTimeout = 3000
                    received.set(runCatching { it.inputStream.read() }.getOrDefault(-1))
                }
            }
        }
        val pin = PinProbe.fetch(Endpoint("127.0.0.1", server.localPort))
        served.join(5000)
        server.close()
        assertArrayEquals(identity.pin, pin)
        assertEquals("the handshake was aborted before any data", -1, received.get())
    }

    @Test
    fun nonTlsAndClosedPortsHaveNoPin() {
        ServerSocket(0, 4, InetAddress.getLoopbackAddress()).use { plain ->
            thread(isDaemon = true) { runCatching { plain.accept().use { it.getOutputStream().write("hello\n".toByteArray()) } } }
            assertNull(PinProbe.fetch(Endpoint("127.0.0.1", plain.localPort), timeoutMs = 1000))
        }
        val closed = ServerSocket(0, 1, InetAddress.getLoopbackAddress()).use { it.localPort }
        assertNull(PinProbe.fetch(Endpoint("127.0.0.1", closed), timeoutMs = 500))
    }
}

/** Tier 2 OTDC on the tablet, and candidate merging into the pinned dial. */
class OtdcProberTest {
    private val hint = bytes(8, 3)

    /** A scripted host responder on loopback: answers each PROBE with [answers]. */
    private fun responder(answers: (WifiContract.Discovery) -> List<WifiContract.Discovery>): DatagramSocket {
        val socket = DatagramSocket(0, InetAddress.getLoopbackAddress())
        thread(isDaemon = true) {
            val buffer = ByteArray(600)
            while (!socket.isClosed) {
                val packet = DatagramPacket(buffer, buffer.size)
                try {
                    socket.receive(packet)
                } catch (_: IOException) {
                    return@thread
                }
                val probe = WifiContract.Discovery.parse(packet.data.copyOf(packet.length)) ?: continue
                if (probe.kind != WifiContract.DiscoveryKind.PROBE) continue
                for (answer in answers(probe)) {
                    val body = answer.serialize()
                    socket.send(DatagramPacket(body, body.size, packet.socketAddress))
                }
            }
        }
        return socket
    }

    private fun reply(probe: WifiContract.Discovery, id: ByteArray = probe.requestId, port: Int = 27184) =
        WifiContract.Discovery(WifiContract.DiscoveryKind.REPLY, id, true, port, hint, "Studio Mac")

    @Test
    fun probesOnScheduleAndKeepsOnlyRepliesToThisRun() {
        val probes = AtomicInteger()
        responder { probe ->
                probes.incrementAndGet()
                listOf(
                    reply(probe),
                    reply(probe, id = bytes(8, 9)), // another tablet's probe
                    WifiContract.Discovery(WifiContract.DiscoveryKind.ANNOUNCE, ByteArray(8), false, 27184, hint, "x"),
                )
            }
            .use { host ->
                val seen = mutableListOf<Pair<WifiContract.Discovery, InetAddress>>()
                OtdcProber(listOf(InetSocketAddress("127.0.0.1", host.localPort)), listOf(0, 150, 300), 300)
                    .run { reply, source -> seen += reply to source }
                assertEquals(3, probes.get())
                assertEquals(3, seen.size)
                assertTrue(seen.all { it.first.kind == WifiContract.DiscoveryKind.REPLY && it.first.hostHint.contentEquals(hint) })
                assertEquals("127.0.0.1", seen.first().second.hostAddress)
                val feed = CandidateFeed()
                seen.forEach { (reply, source) -> feed.offer(source.hostAddress!!, reply.tcpPort) }
                assertEquals(Endpoint("127.0.0.1", 27184), feed.poll())
                assertNull("duplicates collapse", feed.poll())
            }
    }

    @Test
    fun cancelEndsTheRunPromptly() {
        val prober = OtdcProber(listOf(InetSocketAddress("127.0.0.1", 9)), listOf(0, 5_000), 5_000)
        val done = CountDownLatch(1)
        thread {
            prober.run { _, _ -> }
            done.countDown()
        }
        Thread.sleep(100)
        prober.cancel()
        assertTrue(done.await(1, TimeUnit.SECONDS))
    }

    @Test
    fun candidateFeedDropsMalformedHosts() {
        val feed = CandidateFeed()
        feed.offer("studio.local", 27184)
        feed.offer("192.168.1.5", 0)
        feed.offer("fd00::5", 27184)
        assertEquals(Endpoint("fd00::5", 27184), feed.poll())
        assertNull(feed.poll())
    }

    @Test
    fun dialTriesDiscoveredAddressesAfterAStaleSavedOne() {
        val identity = TestIdentity()
        val host = WifiClientTest.ScriptedHost(identity)
        val stranger = WifiClientTest.ScriptedHost(TestIdentity())
        try {
            val stale = ServerSocket(0, 1, InetAddress.getLoopbackAddress()).use { it.localPort } // closed now
            val feed = CandidateFeed()
            val client = WifiClient(HostTrustStore(MemoryTrustFile(), FakeCipher()), connectTimeoutMs = 500)
            thread {
                Thread.sleep(200)
                feed.offer("127.0.0.1", stranger.port) // a different computer: wrong pin, skipped
                feed.offer("127.0.0.1", host.port)
            }
            val channel = client.dial(identity.pin, listOf(Endpoint("127.0.0.1", stale)), feed, discoveryWaitMs = 3_000)
            assertEquals(Endpoint("127.0.0.1", host.port), channel.endpoint)
            channel.close()
        } finally {
            host.close()
            stranger.close()
        }
    }

    @Test
    fun dialGivesUpWhenDiscoveryFindsNothing() {
        val stale = ServerSocket(0, 1, InetAddress.getLoopbackAddress()).use { it.localPort }
        val client = WifiClient(HostTrustStore(MemoryTrustFile(), FakeCipher()), connectTimeoutMs = 300)
        val started = System.nanoTime()
        val failure =
            assertThrows(WifiFailure::class.java) {
                client.dial(bytes(32), listOf(Endpoint("127.0.0.1", stale)), CandidateFeed(), discoveryWaitMs = 400)
            }
        assertEquals(WifiFailure.Kind.UNREACHABLE, failure.kind)
        assertTrue((System.nanoTime() - started) / 1_000_000 < 2_000)
    }
}

/** Opt-in auto-connect and its suppression. */
class AutoConnectTest {
    private fun host(seed: Int, last: Long?, committed: Boolean = true) =
        SavedHost(bytes(32, seed), bytes(16, seed), "Host $seed", listOf(Endpoint("192.168.1.$seed", 27184)), committed, last)

    private val hosts = listOf(host(1, 1_000), host(2, 5_000), host(3, 9_000, committed = false), host(4, null))

    @Test
    fun picksTheLastConnectedCommittedComputerOnlyWhenEnabled() {
        val auto = AutoConnect()
        assertEquals("Host 2", auto.choose(true, wifiMode = true, usbAttached = false, hosts = hosts)?.label)
        assertNull(auto.choose(false, wifiMode = true, usbAttached = false, hosts = hosts))
        assertNull(auto.choose(true, wifiMode = false, usbAttached = false, hosts = hosts))
        assertNull("USB attached", auto.choose(true, wifiMode = true, usbAttached = true, hosts = hosts))
        assertNull("never connected", auto.choose(true, true, false, listOf(host(4, null))))
        assertNull(auto.choose(true, true, false, emptyList()))
    }

    @Test
    fun stopSuppressesUntilManualConnectOrNextLaunch() {
        val auto = AutoConnect()
        auto.onUserStop()
        assertNull(auto.choose(true, true, false, hosts))
        auto.onManualConnect()
        assertNotNull(auto.choose(true, true, false, hosts))
        auto.onUserStop()
        assertNull(auto.choose(true, true, false, hosts))
        auto.onLaunch()
        assertNotNull(auto.choose(true, true, false, hosts))
    }
}

/** Tablet side of USB-assisted pairing: offer once, accept only after offering, same store. */
class UsbWifiPairingTest {
    private val caps = HostCaps(HostOs.MACOS, extended = true, input = true, pressure = true, tilt = true, wifiPairing = true)
    private val identity = TestIdentity()

    private fun provision(label: String = "Studio Mac", endpoints: List<Endpoint> = listOf(Endpoint("127.0.0.1", 27184))) =
        WifiContract.Provision(identity.pin, bytes(16, 4), bytes(32, 5), label, endpoints)

    @Test
    fun legacyHostsNeverSeeAnOfferAndTheTabletOffersOnce() {
        val pairing = UsbWifiPairing("Galaxy Tab", save = {})
        assertNull(pairing.offerFor(caps.copy(wifiPairing = false)))
        val offer = pairing.offerFor(caps)
        assertEquals("Galaxy Tab", WifiContract.parseWifiOffer(offer!!))
        assertNull("once per USB session", pairing.offerFor(caps))
        assertEquals("CAPS bit 5", 0x20, caps.body()[3].toInt() and 0x20)
    }

    @Test
    fun provisionBeforeOfferOrMalformedIsIgnored() {
        val store = HostTrustStore(MemoryTrustFile(), FakeCipher())
        val pairing = UsbWifiPairing("Tab", UsbWifiPairing.saver(store))
        assertNull(pairing.handleProvision(WifiContract.serialize(provision())))
        assertTrue(store.hosts().isEmpty())
        pairing.offerFor(caps)
        assertNull(pairing.handleProvision(byteArrayOf(1, 0, 3)))
        assertTrue(store.hosts().isEmpty())
    }

    @Test
    fun storedCredentialAuthenticatesLikeAQrPairing() {
        val host = WifiClientTest.ScriptedHost(identity)
        try {
            val store = HostTrustStore(MemoryTrustFile(), FakeCipher())
            var provisioned: WifiContract.Provision? = null
            val pairing = UsbWifiPairing("Tab", UsbWifiPairing.saver(store)) { provisioned = it }
            pairing.offerFor(caps)
            val sent = provision(endpoints = listOf(Endpoint("127.0.0.1", host.port)))
            val result = WifiContract.parseWifiProvisionResult(pairing.handleProvision(WifiContract.serialize(sent))!!)
            assertEquals(WifiContract.ProvisionResult(sent.peerId, UsbWifiPairing.STORED), result)
            assertNotNull(provisioned)
            val saved = store.find(identity.pin)!!
            assertTrue("committed: the host commits after this answer", saved.committed)
            assertEquals("Studio Mac", saved.label)
            assertArrayEquals(sent.secret, store.secret(saved))

            host.scripts.put { tablet ->
                val request = tablet.receive()
                assertEquals(Json.Str("connect_request"), request["type"])
                val sessionId = bytes(16, 1)
                val nonce = bytes(32, 2)
                tablet.send(
                    WifiContract.message(
                        "challenge",
                        "session_id" to Json.Str(WifiContract.base64url(sessionId)),
                        "nonce" to Json.Str(WifiContract.base64url(nonce)),
                    )
                )
                val mac = WifiContract.decodeBase64url((tablet.receive()["mac"] as Json.Str).value, 32)
                val ok = WifiContract.verifyProof(sent.secret, identity.pin, sent.peerId, sessionId, nonce, mac)
                tablet.send(if (ok) WifiContract.message("session_ready") else WifiContract.message("error", "code" to Json.Str("invalid_proof")))
            }
            WifiClient(store, connectTimeoutMs = 2000, stageTimeoutMs = 3000).authenticate(saved).close()
            assertNotNull(store.find(identity.pin)?.lastConnectedMillis)
        } finally {
            host.close()
        }
    }

    @Test
    fun hostRevocationForgetsAUsbProvisionedComputer() {
        val host = WifiClientTest.ScriptedHost(identity)
        try {
            val store = HostTrustStore(MemoryTrustFile(), FakeCipher())
            val pairing = UsbWifiPairing("Tab", UsbWifiPairing.saver(store))
            pairing.offerFor(caps)
            pairing.handleProvision(WifiContract.serialize(provision(endpoints = listOf(Endpoint("127.0.0.1", host.port)))))
            host.scripts.put { tablet ->
                tablet.receive()
                tablet.send(WifiContract.message("error", "code" to Json.Str("revoked")))
            }
            val failure =
                assertThrows(WifiFailure::class.java) {
                    WifiClient(store, connectTimeoutMs = 2000, stageTimeoutMs = 3000).authenticate(store.find(identity.pin)!!)
                }
            assertEquals(WifiFailure.Kind.REVOKED, failure.kind)
            assertNull(store.find(identity.pin))
        } finally {
            host.close()
        }
    }

    @Test
    fun storageFailureAnswersStatusTwo() {
        val pairing = UsbWifiPairing("Tab", save = { throw IllegalStateException("keystore") })
        pairing.offerFor(caps)
        val sent = provision()
        val result = WifiContract.parseWifiProvisionResult(pairing.handleProvision(WifiContract.serialize(sent))!!)
        assertEquals(WifiContract.ProvisionResult(sent.peerId, UsbWifiPairing.STORAGE_UNAVAILABLE), result)
    }

    @Test
    fun scannedAndTypedAddressesGoFirst() {
        val store = HostTrustStore(MemoryTrustFile(), FakeCipher())
        val sent = provision(endpoints = listOf(Endpoint("192.168.1.10", 27184), Endpoint("192.168.2.1", 27184)))
        UsbWifiPairing.saver(store)(sent)
        store.addEndpoints(identity.pin, sent.peerId, listOf(Endpoint("192.168.1.77", 27184), Endpoint("192.168.2.1", 27184)))
        assertEquals(
            listOf(Endpoint("192.168.1.77", 27184), Endpoint("192.168.2.1", 27184), Endpoint("192.168.1.10", 27184)),
            store.find(identity.pin)!!.endpoints,
        )
        store.addEndpoints(identity.pin, bytes(16, 1), listOf(Endpoint("10.0.0.9", 27184)))
        assertEquals("another peer ID changes nothing", 3, store.find(identity.pin)!!.endpoints.size)
    }
}

/** The QR code carries exactly the pairing text, decoded with the bundled ZXing. */
class PairingQrTest {
    @Test
    fun qrRoundTripGivesTheSameInvitation() {
        val identity = TestIdentity()
        val now = System.currentTimeMillis() / 1000
        val invitation = WifiContract.Invitation(bytes(16, 1), bytes(32, 2), identity.pin, listOf(Endpoint("192.168.1.10", 27184)), now + 120, "Studio Mac")
        val text = WifiContract.encodeInvitation(invitation)
        val matrix = QRCodeWriter().encode(text, BarcodeFormat.QR_CODE, 400, 400)
        val pixels = IntArray(matrix.width * matrix.height) { if (matrix[it % matrix.width, it / matrix.width]) 0xFF000000.toInt() else -1 }
        val decoded =
            QRCodeReader().decode(BinaryBitmap(HybridBinarizer(RGBLuminanceSource(matrix.width, matrix.height, pixels)))).text
        assertEquals(text, decoded)
        val parsed = WifiContract.parseInvitation(decoded, now)
        assertArrayEquals(identity.pin, parsed.pin)
        assertEquals(invitation.endpoints, parsed.endpoints)
    }

    @Test
    fun foreignQrCodesAreNotInvitations() {
        for (text in listOf("https://example.com", "WIFI:S:home;T:WPA;P:secret;;", "otter-pair:", "otter-pair:!!!")) {
            assertThrows(text, WifiContract.ContractException::class.java) {
                WifiContract.parseInvitation(text, System.currentTimeMillis() / 1000)
            }
        }
    }
}
