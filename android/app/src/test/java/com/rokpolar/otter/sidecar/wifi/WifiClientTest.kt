package com.rokpolar.otter.sidecar.wifi

import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.session.ConnectionPolicy
import com.rokpolar.otter.sidecar.session.ConnectionRequest
import com.rokpolar.otter.sidecar.session.RetryPlan
import com.rokpolar.otter.sidecar.session.WifiDestination
import com.rokpolar.otter.sidecar.transport.WifiClientTransport
import com.rokpolar.otter.sidecar.ui.message
import com.rokpolar.otter.sidecar.wifi.WifiContract.Json
import com.rokpolar.otter.sidecar.wifi.WifiPinningTest.Tablet
import com.rokpolar.otter.sidecar.wifi.WifiPinningTest.TestIdentity
import java.io.IOException
import java.net.InetAddress
import java.security.KeyStoreException
import java.security.ProviderException
import java.security.SecureRandom
import java.util.concurrent.CountDownLatch
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import javax.crypto.AEADBadTagException
import javax.net.ssl.SSLServerSocket
import javax.net.ssl.SSLSocket
import kotlin.concurrent.thread
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** In-memory [TrustFile] that counts writes. */
class MemoryTrustFile : TrustFile {
    @Volatile var text: String? = null
    var writes = 0

    override fun read() = text

    override fun write(text: String) {
        writes++
        this.text = text
    }
}

/** A reversible stand-in for the Keystore: XOR with a fixed pad plus a 4-byte marker. */
class FakeCipher : SecretCipher {
    private val pad = ByteArray(32) { (it * 37 + 11).toByte() }
    var opened = 0
    @Volatile var failure: Exception? = null

    override fun seal(plain: ByteArray) =
        byteArrayOf(0x53, 0x45, 0x41, 0x4C) + ByteArray(plain.size) { (plain[it].toInt() xor pad[it % 32].toInt()).toByte() }

    override fun open(sealed: ByteArray): ByteArray {
        opened++
        failure?.let { throw it }
        require(sealed.copyOfRange(0, 4).contentEquals(byteArrayOf(0x53, 0x45, 0x41, 0x4C)))
        return ByteArray(sealed.size - 4) { (sealed[it + 4].toInt() xor pad[it % 32].toInt()).toByte() }
    }
}

/**
 * The tablet side of docs/WIFI-PROTOCOL.md against a scripted TLS 1.3 host on loopback: each
 * accepted connection runs the next script, after the prefaces were exchanged.
 */
class WifiClientTest {
    companion object {
        private val identity by lazy { TestIdentity() }
        private val random = SecureRandom()

        fun bytes(count: Int) = ByteArray(count).also(random::nextBytes)

        fun str(data: ByteArray) = Json.Str(WifiContract.base64url(data))

        fun hostError(code: String, retryAfter: Long? = null) =
            if (retryAfter == null) {
                WifiContract.message("error", "code" to Json.Str(code))
            } else {
                WifiContract.message("error", "code" to Json.Str(code), "retry_after_ms" to Json.Num(retryAfter))
            }

        val HELLO = WifiPinningTest.SpikeHost.HELLO
    }

    /** Scripted host: each connection takes the next script from [scripts]. */
    class ScriptedHost(identity: TestIdentity) : AutoCloseable {
        private val server =
            (identity.serverContext()
                    .serverSocketFactory
                    .createServerSocket(0, 8, InetAddress.getLoopbackAddress()) as SSLServerSocket)
                .apply { enabledProtocols = arrayOf("TLSv1.3") }
        val port = server.localPort
        val pin = identity.pin
        val scripts = LinkedBlockingQueue<(Tablet) -> Unit>()
        val failures = LinkedBlockingQueue<Throwable>()
        val connections = java.util.concurrent.atomic.AtomicInteger()
        private val acceptor = thread(isDaemon = true) {
            while (!server.isClosed) {
                val socket = try { server.accept() as SSLSocket } catch (e: IOException) { return@thread }
                connections.incrementAndGet()
                thread(isDaemon = true) {
                    socket.use {
                        try {
                            it.soTimeout = 5000
                            it.startHandshake()
                            val peer = Tablet(it)
                            peer.write(WifiContract.preface(0))
                            assertEquals(WifiContract.KNOWN_FEATURES, WifiContract.parsePreface(peer.read(8)).features)
                            val next = scripts.poll(5, TimeUnit.SECONDS) ?: error("no script")
                            next(peer)
                        } catch (e: Throwable) {
                            failures.put(e)
                        }
                    }
                }
            }
        }

        val endpoints = listOf(WifiContract.Endpoint("127.0.0.1", port))

        fun script(block: (Tablet) -> Unit) = scripts.put(block)

        override fun close() {
            server.close()
            acceptor.join(2000)
        }
    }

    private val host = ScriptedHost(identity)
    private val file = MemoryTrustFile()
    private val cipher = FakeCipher()
    private val store = HostTrustStore(file, cipher)

    @After fun tearDown() = host.close()

    private fun client() = WifiClient(store, connectTimeoutMs = 2000, stageTimeoutMs = 3000, approvalTimeoutMs = 4000)

    private fun invitation(pin: ByteArray = host.pin, endpoints: List<WifiContract.Endpoint> = host.endpoints) =
        WifiContract.Invitation(bytes(16), bytes(32), pin, endpoints, System.currentTimeMillis() / 1000 + 120, "Studio Mac")

    /** Host side of connect_request → challenge → proof; returns the verified proof's MAC. */
    private fun Tablet.challenge(secretOf: (ByteArray) -> ByteArray?, reply: Map<String, Json>? = null): ByteArray {
        val request = receive()
        assertEquals(Json.Str("connect_request"), request["type"])
        val peerId = WifiContract.decodeBase64url((request["peer_id"] as Json.Str).value, 16)
        val sessionId = bytes(16)
        val nonce = bytes(32)
        send(WifiContract.message("challenge", "session_id" to str(sessionId), "nonce" to str(nonce)))
        val mac = WifiContract.decodeBase64url((receive()["mac"] as Json.Str).value, 32)
        val secret = secretOf(peerId)
        val ok = secret != null && WifiContract.verifyProof(secret, host.pin, peerId, sessionId, nonce, mac)
        send(reply ?: if (ok) WifiContract.message("session_ready") else hostError("invalid_proof"))
        return mac
    }

    private fun committedHost(pin: ByteArray = host.pin): Pair<SavedHost, ByteArray> {
        val secret = bytes(32)
        val peer = bytes(16)
        store.savePending(pin, peer, secret, "Studio Mac", host.endpoints)
        store.promote(pin, peer)
        return store.find(pin)!! to secret
    }

    private fun transport(saved: SavedHost, locks: WifiLocks? = null) =
        WifiClientTransport(
            WifiDestination(saved.pin, saved.peerId, saved.endpoints, saved.label),
            store,
            newClient = ::client,
            locks = locks,
        )

    // ---- Trust store ----

    @Test
    fun trustStoreSealsSecretsAndSurvivesReload() {
        val secret = bytes(32)
        val peer = bytes(16)
        store.savePending(host.pin, peer, secret, "Mac", host.endpoints)
        assertFalse(store.find(host.pin)!!.committed)
        assertFalse("secret stored in the clear", file.text!!.contains(WifiContract.base64url(secret)))
        store.promote(host.pin, peer)
        val reloaded = HostTrustStore(file, cipher)
        val saved = reloaded.find(host.pin)!!
        assertTrue(saved.committed)
        assertArrayEquals(secret, reloaded.secret(saved))
        assertArrayEquals(peer, saved.peerId)
    }

    @Test
    fun trustStoreKeepsOneRecordPerHostAndForgets() {
        val other = bytes(32)
        store.savePending(host.pin, bytes(16), bytes(32), "Mac", host.endpoints)
        val newer = bytes(16)
        store.savePending(host.pin, newer, bytes(32), "Mac", host.endpoints)
        store.savePending(other, bytes(16), bytes(32), "PC", host.endpoints)
        assertEquals(2, store.hosts().size)
        assertArrayEquals(newer, store.find(host.pin)!!.peerId)
        store.forget(host.pin)
        assertNull(store.find(host.pin))
        assertNotNull(store.find(other))
    }

    @Test
    fun staleUpdatesNeverTouchANewerPairing() {
        val old = bytes(16)
        store.savePending(host.pin, old, bytes(32), "Mac", host.endpoints)
        store.savePending(host.pin, bytes(16), bytes(32), "Mac", host.endpoints)
        store.promote(host.pin, old)
        assertFalse(store.find(host.pin)!!.committed)
    }

    @Test
    fun damagedRecordsAreDroppedNotHalfTrusted() {
        val (saved, _) = committedHost()
        file.text = file.text!!.replace(WifiContract.base64url(saved.peerId), "not-base64!")
        assertTrue(HostTrustStore(file, cipher).hosts().isEmpty())
        file.text = "{garbage"
        assertTrue(HostTrustStore(file, cipher).hosts().isEmpty())
    }

    @Test
    fun markConnectedPutsTheWorkingEndpointFirst() {
        val endpoints = listOf(WifiContract.Endpoint("10.0.0.2", 27184), WifiContract.Endpoint("192.168.1.5", 27184))
        val peer = bytes(16)
        store.savePending(host.pin, peer, bytes(32), "Mac", endpoints)
        store.markConnected(host.pin, peer, endpoints[1], 1234)
        val saved = store.find(host.pin)!!
        assertEquals(listOf(endpoints[1], endpoints[0]), saved.endpoints)
        assertEquals(1234L, saved.lastConnectedMillis)
    }

    @Test
    fun atomicTrustFileReplacesTheWholeFile() {
        val dir = kotlin.io.path.createTempDirectory("otter-trust").toFile()
        try {
            val trust = AtomicTrustFile(java.io.File(dir, "hosts.json"))
            assertNull(trust.read())
            trust.write("one")
            trust.write("two")
            assertEquals("two", trust.read())
            assertEquals(listOf("hosts.json"), dir.list()!!.toList())
        } finally {
            dir.deleteRecursively()
        }
    }

    // ---- Pairing ----

    @Test
    fun autoSelectsOnlyOneOpenComputerAndGroupsItsInterfaces() {
        val targets = PairingTargets()
        fun computer(id: Int, address: Int, open: Boolean) = HostDiscovery.Computer(
            ByteArray(8) { id.toByte() }, "Host", WifiContract.Endpoint("192.168.1.$address", 27184), open,
        )
        val a = computer(1, 3, true)
        targets.update(a)
        targets.update(computer(1, 4, true))
        targets.update(computer(2, 5, false))
        assertEquals(a.id, targets.choice?.id)
        assertEquals(2, targets.endpoints(a).size)
        assertEquals(a.id, targets.matching(listOf(a.endpoint)).single().id)
        targets.update(computer(2, 5, true))
        assertNull(targets.choice)
        targets.selected = a.id
        assertEquals(a.id, targets.choice?.id)
    }

    @Test
    fun pinFormatPreservesLeadingZeros() {
        assertEquals("001234", ManualAddress.pairingCode(" 00-1 234 "))
        for (bad in listOf("12345", "1234567", "12345a", "１２３４５６")) assertNull(ManualAddress.pairingCode(bad))
    }

    @Test
    fun hintMismatchRejectsBeforePairing() {
        val hint = host.pin.copyOf(8)
        hint[0] = hint[0].inc()
        val failure = assertThrows(WifiFailure::class.java) {
            client().pairWithCode(host.endpoints, hint, "001234", "Tab")
        }
        assertEquals(WifiFailure.Kind.PIN_MISMATCH, failure.kind)
        assertTrue(store.hosts().isEmpty())
    }

    private fun Tablet.pinAttempt(code: String): ByteArray {
        val start = receive()
        assertEquals(Json.Str("pin_pair_start"), start["type"])
        val session = bytes(16)
        val nonce = bytes(32)
        send(WifiContract.message("challenge", "session_id" to str(session), "nonce" to str(nonce)))
        val request = receive()
        assertEquals(Json.Str("pin_pair_request"), request["type"])
        assertEquals(start["peer_id"], request["peer_id"])
        val pending = store.find(host.pin)!!
        assertFalse(pending.committed)
        assertEquals(str(pending.peerId), request["peer_id"])
        assertEquals(str(WifiContract.pinMac(code, host.pin, pending.peerId, session, nonce)), request["mac"])
        assertNotEquals(str(WifiContract.pinMac(code, ByteArray(32), pending.peerId, session, nonce)), request["mac"])
        return WifiContract.decodeBase64url((request["secret"] as Json.Str).value, 32)
    }

    @Test
    fun wrongCodePreservesPreviousTrust() {
        val (before, _) = committedHost()
        host.script { peer ->
            peer.pinAttempt("000042")
            peer.send(hostError("invalid_token"))
        }
        val failure = assertThrows(WifiFailure::class.java) {
            client().pairWithCode(host.endpoints, null, "000042", "Tab")
        }
        assertEquals(WifiFailure.Kind.INVALID_TOKEN, failure.kind)
        assertArrayEquals(before.peerId, store.find(host.pin)!!.peerId)
        assertTrue(host.failures.isEmpty())
    }

    @Test
    fun lostPinApprovalRecoversOnPinnedConnection() {
        val secret = LinkedBlockingQueue<ByteArray>()
        host.script { peer ->
            secret.put(peer.pinAttempt("004291"))
            peer.send(WifiContract.message("pair_pending"))
        }
        host.script { peer ->
            assertEquals(Json.Str("pin_pair_start"), peer.receive()["type"])
            peer.send(hostError("expired_invitation"))
        }
        host.script { peer -> peer.challenge({ secret.peek() }) }
        val saved = client().pairWithCode(host.endpoints, host.pin.copyOf(8), "004291", "Tab")
        assertTrue(saved.committed)
        assertEquals(3, host.connections.get())
        assertTrue(host.failures.isEmpty())
    }

    @Test
    fun freshPairingCommitsAfterPairAccepted() {
        val received = LinkedBlockingQueue<Map<String, Json>>()
        val invitation = invitation()
        host.script { peer ->
            val request = peer.receive()
            received.put(request)
            // The pending record exists before the host has answered.
            assertFalse(store.find(host.pin)!!.committed)
            peer.send(WifiContract.message("pair_pending"))
            Thread.sleep(200)
            peer.send(WifiContract.message("pair_accepted"))
        }
        val saved = client().pair(invitation, "Galaxy Tab")
        assertTrue(saved.committed)
        assertEquals("Studio Mac", saved.label)
        val request = received.take()
        assertEquals(Json.Str("pair_request"), request["type"])
        assertEquals(str(invitation.id), request["invitation_id"])
        assertEquals(str(invitation.token), request["token"])
        assertEquals(Json.Str("Galaxy Tab"), request["label"])
        assertEquals(str(saved.peerId), request["peer_id"])
        assertEquals(request["secret"], str(store.secret(saved)!!))
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    @Test
    fun rejectedPairingLeavesNothingSaved() {
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("pair_pending"))
            peer.send(hostError("rejected"))
        }
        val failure = assertThrows(WifiFailure::class.java) { client().pair(invitation(), "Tab") }
        assertEquals(WifiFailure.Kind.REJECTED, failure.kind)
        assertTrue(failure.terminal)
        assertTrue(store.hosts().isEmpty())
    }

    @Test
    fun expiredOrWrongInvitationIsReportedAndCleanedUp() {
        for ((code, kind) in listOf(
            "expired_invitation" to WifiFailure.Kind.EXPIRED_INVITATION,
            "invalid_token" to WifiFailure.Kind.INVALID_TOKEN,
            "busy" to WifiFailure.Kind.BUSY,
        )) {
            host.script { peer ->
                peer.receive()
                peer.send(hostError(code))
            }
            // An expired answer makes the client probe the pending credentials once.
            if (code == "expired_invitation") host.script { peer -> peer.challenge({ null }, hostError("revoked")) }
            val failure = assertThrows(WifiFailure::class.java) { client().pair(invitation(), "Tab") }
            assertEquals(code, kind, failure.kind)
            assertTrue(code, store.hosts().isEmpty())
        }
        // An invitation past its expiry (plus skew) is refused before dialing.
        val stale = WifiContract.encodeInvitation(invitation().let {
            WifiContract.Invitation(it.id, it.token, it.pin, it.endpoints, 1_000_000, it.label)
        })
        val parse = assertThrows(WifiContract.ContractException::class.java) {
            WifiContract.parseInvitation(stale, System.currentTimeMillis() / 1000)
        }
        assertEquals("expired_invitation", parse.code)
    }

    /** `pair_accepted` was lost: the retry finds the invitation spent, and the proof recovers it. */
    @Test
    fun lostPairAcceptedIsRecoveredWithAConnectProof() {
        val secrets = LinkedBlockingQueue<Pair<ByteArray, ByteArray>>()
        host.script { peer ->
            val request = peer.receive()
            secrets.put(
                WifiContract.decodeBase64url((request["peer_id"] as Json.Str).value) to
                    WifiContract.decodeBase64url((request["secret"] as Json.Str).value)
            )
            peer.send(WifiContract.message("pair_pending"))
            // The host approves and commits, but the connection drops before pair_accepted.
        }
        host.script { peer ->
            peer.receive()
            peer.send(hostError("expired_invitation"))
        }
        host.script { peer ->
            val (peerId, secret) = secrets.peek()
            peer.challenge({ if (it.contentEquals(peerId)) secret else null })
        }
        val saved = client().pair(invitation(), "Tab")
        assertTrue(saved.committed)
        assertArrayEquals(secrets.take().first, saved.peerId)
        assertEquals(3, host.connections.get())
    }

    @Test
    fun recoveryThatTheHostNeverCommittedIsDropped() {
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("pair_pending"))
        }
        host.script { peer ->
            peer.receive()
            peer.send(hostError("expired_invitation"))
        }
        host.script { peer -> peer.challenge({ null }, hostError("revoked")) }
        val failure = assertThrows(WifiFailure::class.java) { client().pair(invitation(), "Tab") }
        assertEquals(WifiFailure.Kind.REJECTED, failure.kind)
        assertTrue(store.hosts().isEmpty())
    }

    /** Pairing again with a saved computer: an attempt the host never committed keeps the old pairing. */
    @Test
    fun failedRecoveryRestoresThePreviousPairing() {
        val (before, secret) = committedHost()
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("pair_pending"))
        }
        host.script { peer ->
            peer.receive()
            peer.send(hostError("expired_invitation"))
        }
        host.script { peer -> peer.challenge({ null }, hostError("revoked")) }
        val failure = assertThrows(WifiFailure::class.java) { client().pair(invitation(), "Tab") }
        assertEquals(WifiFailure.Kind.REJECTED, failure.kind)
        val kept = store.find(host.pin)!!
        assertTrue(kept.committed)
        assertArrayEquals(before.peerId, kept.peerId)
        assertArrayEquals(secret, store.secret(kept))
    }

    private fun assertOnlyThePairing(before: SavedHost, secret: ByteArray) {
        for (current in listOf(store, HostTrustStore(file, cipher))) {
            val kept = current.find(host.pin)!!
            assertTrue(kept.committed)
            assertArrayEquals(before.peerId, kept.peerId)
            assertArrayEquals(secret, current.secret(kept))
        }
        assertEquals(1, Regex("\"sealed\"").findAll(file.text!!).count())
    }

    @Test
    fun rejectedPairingAgainKeepsThePreviousPairing() {
        val (before, secret) = committedHost()
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("pair_pending"))
            peer.send(hostError("rejected"))
        }
        val failure = assertThrows(WifiFailure::class.java) { client().pair(invitation(), "Tab") }
        assertEquals(WifiFailure.Kind.REJECTED, failure.kind)
        assertOnlyThePairing(before, secret)
    }

    @Test
    fun cancelledPairingAgainKeepsThePreviousPairing() {
        val (before, secret) = committedHost()
        val client = client()
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("pair_pending"))
            client.cancel()
        }
        val failure = assertThrows(WifiFailure::class.java) { client.pair(invitation(), "Tab") }
        assertEquals(WifiFailure.Kind.UNREACHABLE, failure.kind)
        assertOnlyThePairing(before, secret)
    }

    @Test
    fun timedOutPairingAgainKeepsThePreviousPairing() {
        val (before, secret) = committedHost()
        val client = WifiClient(store, connectTimeoutMs = 2000, stageTimeoutMs = 1000, approvalTimeoutMs = 500)
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("pair_pending"))
            assertThrows(IOException::class.java) { peer.receive() } // nobody answers on the computer
        }
        host.script { peer -> assertThrows(IOException::class.java) { peer.receive(); peer.receive() } }
        val failure = assertThrows(WifiFailure::class.java) { client.pair(invitation(), "Tab") }
        assertEquals(WifiFailure.Kind.UNREACHABLE, failure.kind)
        assertOnlyThePairing(before, secret)
    }

    /** Without an earlier pairing, the pending credentials are the only way to recover. */
    @Test
    fun cancelledFirstPairingKeepsThePendingCredentials() {
        val client = client()
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("pair_pending"))
            client.cancel()
        }
        assertThrows(WifiFailure::class.java) { client.pair(invitation(), "Tab") }
        assertFalse(HostTrustStore(file, cipher).find(host.pin)!!.committed)
    }

    /** The app dies while the computer asks: the file as it was then still connects. */
    @Test
    fun restartWhilePairingAgainStillConnectsWithThePreviousPairing() {
        val (before, secret) = committedHost()
        val atRequest = MemoryTrustFile()
        host.script { peer ->
            peer.receive()
            atRequest.text = file.text
            peer.send(hostError("rejected"))
        }
        assertThrows(WifiFailure::class.java) { client().pair(invitation(), "Tab") }
        assertEquals(2, Regex("\"sealed\"").findAll(atRequest.text!!).count())

        val restarted = HostTrustStore(atRequest, cipher)
        val kept = restarted.find(host.pin)!!
        assertArrayEquals(before.peerId, kept.peerId)
        host.script { it.challenge({ secret }) }
        WifiClient(restarted, connectTimeoutMs = 2000, stageTimeoutMs = 3000).authenticate(kept).close()
        assertEquals(1, Regex("\"sealed\"").findAll(atRequest.text!!).count())
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    @Test
    fun acceptedPairingAgainReplacesThePreviousPairing() {
        val (before, _) = committedHost()
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("pair_pending"))
            peer.send(WifiContract.message("pair_accepted"))
        }
        val saved = client().pair(invitation(), "Tab")
        assertTrue(saved.committed)
        assertNotEquals(before.peerId.toList(), saved.peerId.toList())
        assertNull(store.find(host.pin, before.peerId))
        assertOnlyThePairing(saved, store.secret(saved)!!)
    }

    /** The saved pairing goes on connecting while the computer is being paired again. */
    @Test
    fun previousPairingStillConnectsWhilePairingAgain() {
        val (before, secret) = committedHost()
        store.stagePairing(host.pin, bytes(16), bytes(32), "Studio Mac", host.endpoints)
        host.script { it.challenge({ secret }) }
        val transport = transport(before)
        assertTrue(transport.start { _, _ -> thread {} })
        transport.stop()
        assertNotNull(store.find(host.pin, before.peerId)!!.lastConnectedMillis)
    }

    /** Pairs again; the answer is lost and the Keystore fails. Returns the old pairing, its secret and the new secret. */
    private fun pairAgainWithoutKeystore(): Triple<SavedHost, ByteArray, ByteArray> {
        val (before, secret) = committedHost()
        val sent = LinkedBlockingQueue<ByteArray>()
        cipher.failure = AEADBadTagException() // not retried, so the test is quick
        host.loseTheAnswer(sent)
        host.expectNoRequest()
        assertThrows(WifiFailure::class.java) { client().pair(invitation(), "Tab") }
        cipher.failure = null
        return Triple(before, secret, sent.take())
    }

    /** Connects to the computer the screen lists, as MainActivity does. */
    private fun reconnect(trust: HostTrustStore, saved: SavedHost = trust.hosts().single()): WifiFailure? {
        val transport = WifiClientTransport(
            WifiDestination(saved.pin, saved.peerId, saved.endpoints, saved.label),
            trust,
            newClient = { WifiClient(trust, connectTimeoutMs = 2000, stageTimeoutMs = 3000) },
            locks = null,
        )
        val opened = transport.start { _, _ -> thread {} }
        transport.stop()
        assertEquals(opened, transport.openFailure == null)
        return transport.openFailure
    }

    /** The computer had dropped the old pairing and committed the new one. */
    @Test
    fun reconnectRecoversTheNewPairingWhenTheOldOneIsRevokedEvenAfterARestart() {
        for (restart in listOf(false, true)) {
            val (before, _, newSecret) = pairAgainWithoutKeystore()
            val trust = if (restart) HostTrustStore(file, cipher) else store
            val listed = trust.hosts().single()
            assertArrayEquals(before.peerId, listed.peerId)
            host.script { it.challenge({ null }, hostError("revoked")) }
            host.script { it.challenge({ newSecret }) }
            assertNull(reconnect(trust, listed))
            val saved = trust.find(host.pin)!!
            assertTrue(saved.committed)
            assertNotEquals(before.peerId.toList(), saved.peerId.toList())
            assertNotNull(saved.lastConnectedMillis)
            assertOnlyThePairing(saved, newSecret)
            // The screen still holds the old destination; its next reconnect works too.
            host.script { it.challenge({ newSecret }) }
            assertNull(reconnect(trust, listed))
        }
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    /** The app is killed while the computer asks about a third pairing. */
    @Test
    fun pairingKeptForRecoveryStillConnectsAfterAThirdAttemptIsKilled() {
        val (before, _, newSecret) = pairAgainWithoutKeystore()
        val killed = MemoryTrustFile()
        host.script { peer ->
            peer.receive()
            killed.text = file.text
            peer.send(hostError("rejected"))
        }
        assertThrows(WifiFailure::class.java) { client().pair(invitation(), "Tab") }
        assertEquals(3, Regex("\"sealed\"").findAll(killed.text!!).count())
        assertEquals("the rejected attempt is gone", 2, Regex("\"sealed\"").findAll(file.text!!).count())

        val restarted = HostTrustStore(killed, cipher)
        assertArrayEquals(before.peerId, restarted.hosts().single().peerId)
        assertEquals(2, Regex("\"sealed\"").findAll(killed.text!!).count())
        host.script { it.challenge({ null }, hostError("revoked")) }
        host.script { it.challenge({ newSecret }) }
        assertNull(reconnect(restarted))
        val saved = restarted.findCommitted(host.pin)!!
        assertArrayEquals(newSecret, restarted.secret(saved))
        assertEquals(1, Regex("\"sealed\"").findAll(killed.text!!).count())
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    /** While the computer asks about a third pairing, a reconnect settles the other two; then it is rejected. */
    private fun rejectThirdPairingAfter(reconnecting: () -> Unit) {
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("pair_pending"))
            reconnecting()
            peer.send(hostError("rejected"))
        }
        val failure = assertThrows(WifiFailure::class.java) { client().pair(invitation(), "Tab") }
        assertEquals(WifiFailure.Kind.REJECTED, failure.kind)
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    @Test
    fun rejectedThirdPairingKeepsWhatAReconnectRecoveredMeanwhile() {
        val (_, _, newSecret) = pairAgainWithoutKeystore()
        rejectThirdPairingAfter {
            host.script { it.challenge({ null }, hostError("revoked")) }
            host.script { it.challenge({ newSecret }) }
            assertNull(reconnect(store))
        }
        assertOnlyThePairing(store.find(host.pin)!!, newSecret)
    }

    @Test
    fun rejectedThirdPairingKeepsOnlyTheOldPairingThatConnectedMeanwhile() {
        val (before, secret, _) = pairAgainWithoutKeystore()
        rejectThirdPairingAfter {
            host.script { it.challenge({ secret }) }
            assertNull(reconnect(store))
        }
        assertOnlyThePairing(before, secret)
    }

    @Test
    fun rejectedThirdPairingLeavesNothingWhenTheOthersWereRevokedMeanwhile() {
        pairAgainWithoutKeystore()
        rejectThirdPairingAfter {
            repeat(2) { host.script { it.challenge({ null }, hostError("revoked")) } }
            assertEquals(WifiFailure.Kind.REVOKED, reconnect(store)?.kind)
        }
        assertTrue(store.hosts().isEmpty())
        assertFalse(file.text!!.contains("sealed"))
    }

    @Test
    fun acceptedThirdPairingReplacesBothOthers() {
        pairAgainWithoutKeystore()
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("pair_pending"))
            peer.send(WifiContract.message("pair_accepted"))
        }
        val saved = client().pair(invitation(), "Tab")
        assertOnlyThePairing(saved, store.secret(saved)!!)
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    /** Neither pairing was ever confirmed; the computer only knows the first. */
    @Test
    fun revokedPendingPairingFallsBackToTheOneKeptForRecovery() {
        val peer = bytes(16)
        val secret = bytes(32)
        store.savePending(host.pin, peer, secret, "Studio Mac", host.endpoints)
        store.keepForRecovery(host.pin, peer)
        store.savePending(host.pin, bytes(16), bytes(32), "Studio Mac", host.endpoints)
        host.script { it.challenge({ null }, hostError("revoked")) }
        host.script { it.challenge({ secret }) }
        assertNull(reconnect(store))
        assertArrayEquals(peer, store.find(host.pin)!!.peerId)
        assertOnlyThePairing(store.find(host.pin)!!, secret)
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    @Test
    fun reconnectWithTheOldPairingDropsTheOneKeptForRecovery() {
        val (before, secret, _) = pairAgainWithoutKeystore()
        host.script { it.challenge({ secret }) }
        assertNull(reconnect(HostTrustStore(file, cipher)))
        assertOnlyThePairing(before, secret)
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    @Test
    fun reconnectForgetsBothPairingsWhenBothAreRevoked() {
        pairAgainWithoutKeystore()
        repeat(2) { host.script { it.challenge({ null }, hostError("revoked")) } }
        assertEquals(WifiFailure.Kind.REVOKED, reconnect(store)?.kind)
        assertTrue(store.hosts().isEmpty())
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    /** Nothing is given up until the computer has answered for both pairings. */
    @Test
    fun interruptedRecoveryIsRetriedByTheNextReconnect() {
        val (before, _, newSecret) = pairAgainWithoutKeystore()
        host.script { it.challenge({ null }, hostError("revoked")) }
        host.script { it.receive() } // the connection drops
        val failure = reconnect(store)!!
        assertEquals(WifiFailure.Kind.UNREACHABLE, failure.kind)
        assertFalse(failure.terminal)
        host.script { it.challenge({ null }, hostError("revoked")) }
        host.script { it.challenge({ newSecret }) }
        assertNull(reconnect(HostTrustStore(file, cipher), before))
        assertOnlyThePairing(store.find(host.pin)!!, newSecret)
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    @Test
    fun busyDuringRecoveryCommitsTheNewPairing() {
        val (_, _, newSecret) = pairAgainWithoutKeystore()
        host.script { it.challenge({ null }, hostError("revoked")) }
        host.script { it.challenge({ newSecret }, hostError("busy")) }
        assertEquals(WifiFailure.Kind.BUSY, reconnect(store)?.kind)
        assertOnlyThePairing(store.find(host.pin)!!, newSecret)
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    /** The old secret can't be opened any more, but the new one was sealed with a new key. */
    @Test
    fun lostOldSecretRecoversTheNewPairing() {
        val (_, secret, newSecret) = pairAgainWithoutKeystore()
        val sealed = WifiContract.base64url(cipher.seal(secret))
        assertTrue(file.text!!.contains(sealed))
        file.text = file.text!!.replace(sealed, WifiContract.base64url(bytes(36).also { it[0] = 0 }))
        host.expectNoRequest()
        host.script { it.challenge({ newSecret }) }
        assertNull(reconnect(HostTrustStore(file, cipher)))
        assertOnlyThePairing(HostTrustStore(file, cipher).find(host.pin)!!, newSecret)
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    @Test
    fun cancelAfterAKeystoreFailureKeepsTheCredentialsForRecovery() {
        val (before, _) = committedHost()
        cipher.failure = KeyStoreException("busy")
        val client = client()
        host.loseTheAnswer(LinkedBlockingQueue())
        host.script { peer ->
            assertThrows(IOException::class.java) { peer.receive() }
            Thread.sleep(200) // into the pause before the next try
            client.cancel()
        }
        assertThrows(WifiFailure::class.java) { client.pair(invitation(), "Tab") }
        val restarted = HostTrustStore(file, cipher)
        assertArrayEquals(before.peerId, restarted.findCommitted(host.pin)!!.peerId)
        assertNotNull(restarted.findRecoverable(host.pin))
    }

    /** USB provisioning replaces the pending record before the computer's answer arrives. */
    private fun provision(peer: ByteArray) =
        store.saveProvisioned(host.pin, peer, bytes(32), "Studio Mac", host.endpoints)

    private fun assertProvisioned(peer: ByteArray) {
        assertArrayEquals(peer, store.hosts().single().peerId)
        assertArrayEquals(peer, store.find(host.pin)!!.peerId)
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    @Test
    fun acceptedPairingThatWasReplacedMeanwhileIsNotASuccess() {
        val provisioned = bytes(16)
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("pair_pending"))
            provision(provisioned)
            peer.send(WifiContract.message("pair_accepted"))
        }
        assertThrows(WifiFailure::class.java) { client().pair(invitation(), "Tab") }
        assertProvisioned(provisioned)
    }

    @Test
    fun recoveredPairingThatWasReplacedMeanwhileIsNotASuccess() {
        for (reply in listOf(WifiContract.message("session_ready"), hostError("busy"))) {
            val provisioned = bytes(16)
            host.loseTheAnswer(LinkedBlockingQueue())
            host.script { peer -> peer.challenge({ provision(provisioned); null }, reply) }
            assertThrows(WifiFailure::class.java) { client().pair(invitation(), "Tab") }
            assertProvisioned(provisioned)
        }
    }

    /** An old attempt still in flight is told `revoked` after the tablet paired again. */
    @Test
    fun lateRevocationOfAnOldPairingKeepsTheNewerOne() {
        val (old, _) = committedHost()
        val newer = bytes(16)
        host.script { peer ->
            peer.challenge({ store.savePending(host.pin, newer, bytes(32), "Studio Mac", host.endpoints); null },
                hostError("revoked"))
        }
        val failure = assertThrows(WifiFailure::class.java) { client().authenticate(old) }
        assertEquals(WifiFailure.Kind.REVOKED, failure.kind)
        assertArrayEquals(newer, store.find(host.pin)!!.peerId)
    }

    /** Lengths outside 1..16384 end the attempt before a body is read or allocated. */
    @Test
    fun hostileAuthFrameLengthsAreProtocolErrors() {
        val (saved, _) = committedHost()
        for (header in listOf("00000000", "01400000", "ffffffff", "00000080")) {
            host.script { peer ->
                peer.receive()
                peer.write(header.chunked(2).map { it.toInt(16).toByte() }.toByteArray())
            }
            val failure = assertThrows(header, WifiFailure::class.java) { client().authenticate(saved) }
            assertEquals(header, WifiFailure.Kind.PROTOCOL_ERROR, failure.kind)
        }
        assertNotNull(store.find(host.pin))
    }

    @Test
    fun pairingWithTheWrongPinSendsNothing() {
        val wrong = host.pin.copyOf().also { it[0] = (it[0].toInt() xor 1).toByte() }
        val failure = assertThrows(WifiFailure::class.java) { client().pair(invitation(pin = wrong), "Tab") }
        assertEquals(WifiFailure.Kind.PIN_MISMATCH, failure.kind)
        assertTrue(store.hosts().isEmpty())
        assertNull(host.scripts.peek()) // no script consumed: the TLS handshake failed first
    }

    // ---- Reconnect ----

    @Test
    fun savedReconnectReachesSessionReadyAndHandsOverTheStreams() {
        val (saved, secret) = committedHost()
        val hello = LinkedBlockingQueue<ByteArray>()
        host.script { peer ->
            peer.challenge({ secret })
            hello.put(peer.read(HELLO.size))
        }
        val sessionEnded = CountDownLatch(1)
        val opened = transport(saved).start { _, output ->
            output.write(HELLO)
            output.flush()
            thread { sessionEnded.await(2, TimeUnit.SECONDS) }
        }
        assertTrue(opened)
        assertArrayEquals(HELLO, hello.poll(5, TimeUnit.SECONDS))
        sessionEnded.countDown()
        assertNotNull(store.find(host.pin)!!.lastConnectedMillis)
        assertEquals("the secret is opened once, after TLS", 1, cipher.opened)
    }

    @Test
    fun pendingRecordIsPromotedByItsFirstProof() {
        val secret = bytes(32)
        val peer = bytes(16)
        store.savePending(host.pin, peer, secret, "Mac", host.endpoints)
        host.script { it.challenge({ secret }) }
        client().authenticate(store.find(host.pin)!!).close()
        assertTrue(store.find(host.pin)!!.committed)
    }

    @Test
    fun wrongPinIsTerminalAndNeverReadsTheSecret() {
        val wrong = host.pin.copyOf().also { it[5] = (it[5].toInt() xor 1).toByte() }
        val (saved, _) = committedHost(pin = wrong)
        val transport = transport(saved)
        assertFalse(transport.start { _, _ -> error("must not connect") })
        assertEquals(WifiFailure.Kind.PIN_MISMATCH, transport.openFailure?.kind)
        assertEquals(0, cipher.opened)
        val plan = ConnectionPolicy().afterOpenFailure(ConnectionRequest.Wifi(destination(saved)), 0, transport.openFailure)
        assertEquals(RetryPlan.Stop(transport.openFailure!!), plan)
    }

    @Test
    fun invalidProofIsTerminal() {
        val (saved, _) = committedHost()
        host.script { it.challenge({ bytes(32) }) }
        val transport = transport(saved)
        assertFalse(transport.start { _, _ -> error("must not connect") })
        assertEquals(WifiFailure.Kind.INVALID_PROOF, transport.openFailure?.kind)
        assertTrue(transport.openFailure!!.terminal)
        assertNotNull("invalid_proof keeps the record for the user to decide", store.find(host.pin))
    }

    @Test
    fun everyProofIsBoundToItsChallenge() {
        val (saved, secret) = committedHost()
        val macs = LinkedBlockingQueue<ByteArray>()
        repeat(2) { host.script { peer -> macs.put(peer.challenge({ secret })) } }
        repeat(2) { client().authenticate(saved).close() }
        val first = macs.take()
        val second = macs.take()
        assertNotEquals(first.toList(), second.toList())
        // Replaying the first proof against a fresh challenge fails.
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("challenge", "session_id" to str(bytes(16)), "nonce" to str(bytes(32))))
            val replayed = WifiContract.decodeBase64url((peer.receive()["mac"] as Json.Str).value)
            assertFalse(replayed.contentEquals(first))
            peer.send(hostError("invalid_proof"))
        }
        assertThrows(WifiFailure::class.java) { client().authenticate(saved) }
    }

    @Test
    fun revokedForgetsTheComputer() {
        val (saved, _) = committedHost()
        host.script { it.challenge({ null }, hostError("revoked")) }
        val transport = transport(saved)
        assertFalse(transport.start { _, _ -> error("must not connect") })
        assertEquals(WifiFailure.Kind.REVOKED, transport.openFailure?.kind)
        assertNull(store.find(host.pin))
        // The next attempt fails without dialing.
        val again = transport(saved)
        assertFalse(again.start { _, _ -> error("must not connect") })
        assertEquals(WifiFailure.Kind.REVOKED, again.openFailure?.kind)
        assertEquals(1, host.connections.get())
    }

    /** The host side of an attempt that ends on the tablet before `connect_request` is sent. */
    private fun ScriptedHost.expectNoRequest() = script { peer ->
        assertThrows(IOException::class.java) { peer.receive() }
    }

    @Test
    fun transientKeystoreFailureKeepsTheRecordAndTheNextAttemptConnects() {
        for (error in listOf(KeyStoreException("busy"), ProviderException("busy"))) {
            val (saved, secret) = committedHost()
            val before = file.text
            cipher.failure = error
            host.expectNoRequest()
            val transport = transport(saved)
            assertFalse(transport.start { _, _ -> error("must not connect") })
            val failure = transport.openFailure!!
            assertEquals(WifiFailure.Kind.KEYSTORE_UNAVAILABLE, failure.kind)
            assertFalse(failure.terminal)
            assertSame(error, failure.cause)
            assertEquals(before, file.text)
            val request = ConnectionRequest.Wifi(destination(saved))
            val plan = ConnectionPolicy(random = { 0.5 }).afterOpenFailure(request, 0, failure)
            assertEquals(RetryPlan.Open(request, 1_000), plan)

            cipher.failure = null
            host.script { it.challenge({ secret }) }
            client().authenticate(saved).close() // returns only after session_ready
            assertNotNull(store.find(host.pin)!!.lastConnectedMillis)
        }
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    @Test
    fun permanentKeystoreFailureStopsRetryingButKeepsTheRecord() {
        val (saved, _) = committedHost()
        val before = file.text
        cipher.failure = AEADBadTagException()
        host.expectNoRequest()
        val transport = transport(saved)
        assertFalse(transport.start { _, _ -> error("must not connect") })
        val failure = transport.openFailure!!
        assertEquals(WifiFailure.Kind.KEYSTORE_CORRUPTED, failure.kind)
        assertTrue(failure.terminal)
        assertEquals(before, file.text)
        val plan = ConnectionPolicy().afterOpenFailure(ConnectionRequest.Wifi(destination(saved)), 0, failure)
        assertEquals(RetryPlan.Stop(failure), plan)
    }

    /** The host takes the pairing request, but its answer is lost; then the invitation is spent. */
    private fun ScriptedHost.loseTheAnswer(secret: LinkedBlockingQueue<ByteArray>) {
        script { peer ->
            secret.put(WifiContract.decodeBase64url((peer.receive()["secret"] as Json.Str).value))
            peer.send(WifiContract.message("pair_pending"))
        }
        script { peer ->
            peer.receive()
            peer.send(hostError("expired_invitation"))
        }
    }

    @Test
    fun recoveryOutlastsAShortKeystoreFailure() {
        val sent = LinkedBlockingQueue<ByteArray>()
        cipher.failure = KeyStoreException("busy")
        host.loseTheAnswer(sent)
        host.script { peer ->
            assertThrows(IOException::class.java) { peer.receive() }
            cipher.failure = null // well within the pause before the next try
        }
        host.script { it.challenge({ sent.peek() }) }
        val saved = client().pair(invitation(), "Tab")
        assertTrue(saved.committed)
        assertArrayEquals(sent.peek(), store.secret(saved))
        assertEquals(4, host.connections.get())
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    @Test
    fun cancelStopsRecoveryWhileTheKeystoreIsUnavailable() {
        cipher.failure = KeyStoreException("busy")
        val client = client()
        host.loseTheAnswer(LinkedBlockingQueue())
        host.script { peer ->
            assertThrows(IOException::class.java) { peer.receive() }
            client.cancel()
        }
        assertThrows(WifiFailure::class.java) { client.pair(invitation(), "Tab") }
        assertEquals(3, host.connections.get())
        assertFalse(store.find(host.pin)!!.committed)
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    /** The host may have committed the new credentials, so a Keystore failure must not drop them. */
    @Test
    fun keystoreFailureDuringRecoveryKeepsThePendingCredentials() {
        for ((error, kind) in listOf(
            KeyStoreException("busy") to WifiFailure.Kind.KEYSTORE_UNAVAILABLE,
            AEADBadTagException() to WifiFailure.Kind.KEYSTORE_CORRUPTED,
        )) {
            val (before, _) = committedHost()
            val sent = LinkedBlockingQueue<ByteArray>()
            cipher.failure = error
            host.loseTheAnswer(sent)
            // A Keystore that may come back is tried again; a lost key isn't.
            val tries = if (kind == WifiFailure.Kind.KEYSTORE_UNAVAILABLE) 5 else 1
            repeat(tries) { host.expectNoRequest() }
            val connections = host.connections.get()
            val failure = assertThrows(WifiFailure::class.java) { client().pair(invitation(), "Tab") }
            assertEquals(kind, failure.kind)
            assertEquals(2 + tries, host.connections.get() - connections)
            val pending = store.find(host.pin)!!
            assertFalse(pending.committed)
            assertNotEquals(before.peerId.toList(), pending.peerId.toList())

            cipher.failure = null
            host.script { it.challenge({ sent.peek() }) }
            client().authenticate(pending).close()
            assertTrue(store.find(host.pin)!!.committed)
        }
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    @Test
    fun keystoreFailuresHaveTheirOwnMessageInEveryLanguage() {
        assertEquals(R.string.wifi_error_keystore_unavailable, WifiFailure.Kind.KEYSTORE_UNAVAILABLE.message())
        assertEquals(R.string.wifi_error_keystore_corrupted, WifiFailure.Kind.KEYSTORE_CORRUPTED.message())
        val files = java.io.File("src/main/res").listFiles()!!.map { java.io.File(it, "strings.xml") }.filter { it.exists() }
        assertEquals(10, files.size)
        for (strings in files) {
            for (name in listOf("wifi_error_keystore_unavailable", "wifi_error_keystore_pairing", "wifi_error_keystore_corrupted")) {
                assertTrue("$strings $name", Regex("<string name=\"$name\">[^<]+</string>").containsMatchIn(strings.readText()))
            }
        }
    }

    @Test
    fun busyIsRetriedAfterTheHostsDelay() {
        val (saved, secret) = committedHost()
        host.script { it.challenge({ secret }, hostError("busy", retryAfter = 7_000)) }
        val transport = transport(saved)
        assertFalse(transport.start { _, _ -> error("must not connect") })
        val failure = transport.openFailure!!
        assertEquals(WifiFailure.Kind.BUSY, failure.kind)
        assertFalse(failure.terminal)
        val plan = ConnectionPolicy(random = { 0.5 }).afterOpenFailure(ConnectionRequest.Wifi(destination(saved)), 0, failure)
        assertEquals(7_000L, (plan as RetryPlan.Open).delayMillis)
        assertNotNull(store.find(host.pin))
    }

    @Test
    fun mediaBeforeSessionReadyIsAProtocolError() {
        val (saved, _) = committedHost()
        host.script { peer ->
            peer.receive()
            peer.write(HELLO) // a binary packet where the challenge belongs
        }
        val transport = transport(saved)
        assertFalse(transport.start { _, _ -> error("must not connect") })
        assertEquals(WifiFailure.Kind.PROTOCOL_ERROR, transport.openFailure?.kind)
        assertTrue(transport.openFailure!!.terminal)
    }

    @Test
    fun unreachableHostIsRetriedWithBackoff() {
        val (saved, _) = committedHost()
        host.close()
        val transport = transport(saved)
        assertFalse(transport.start { _, _ -> error("must not connect") })
        assertEquals(WifiFailure.Kind.UNREACHABLE, transport.openFailure?.kind)
        val plan = ConnectionPolicy(random = { 0.5 }).afterOpenFailure(ConnectionRequest.Wifi(destination(saved)), 2, transport.openFailure)
        assertEquals(4_000L, (plan as RetryPlan.Open).delayMillis)
    }

    @Test
    fun stopUnblocksAStalledHandshake() {
        val (saved, _) = committedHost()
        host.script { Thread.sleep(3000) } // never sends the challenge
        val transport = transport(saved)
        val result = LinkedBlockingQueue<Boolean>()
        thread { result.put(transport.start { _, _ -> error("must not connect") }) }
        Thread.sleep(300)
        val started = System.nanoTime()
        transport.stop()
        assertEquals(false, result.poll(2, TimeUnit.SECONDS))
        assertTrue(System.nanoTime() - started < 1_500_000_000L)
    }

    // ---- Wi-Fi locks ----

    private class FakeLock(private val denied: Boolean) : WifiLockHandle {
        var held = false

        override fun acquire() {
            if (denied) throw SecurityException("WAKE_LOCK")
            held = true
        }

        override fun release() {
            held = false
        }
    }

    @Test
    fun deniedWifiLockStillStreamsAndIsRecorded() {
        val created = mutableMapOf<WifiLocks.Mode, FakeLock>()
        val locks = WifiLocks { mode -> FakeLock(denied = mode == WifiLocks.Mode.LOW_LATENCY).also { created[mode] = it } }
        val status = locks.acquire()
        assertEquals("HIGH_PERF=held LOW_LATENCY=denied", status)
        assertEquals(1, locks.heldCount)
        locks.release()
        assertFalse(created.getValue(WifiLocks.Mode.HIGH_PERF).held)
        assertEquals("HIGH_PERF=unavailable LOW_LATENCY=unavailable", WifiLocks { null }.acquire())

        val (saved, secret) = committedHost()
        host.script { peer ->
            peer.challenge({ secret })
            peer.read(HELLO.size)
        }
        val ended = CountDownLatch(1)
        val transport = transport(saved, locks)
        assertTrue(transport.start { _, output ->
            assertEquals(0, transport.wifiFeatures)
            output.write(HELLO)
            output.flush()
            thread { ended.await(2, TimeUnit.SECONDS) }
        })
        assertTrue(created.getValue(WifiLocks.Mode.HIGH_PERF).held)
        ended.countDown()
        Thread.sleep(200)
        assertFalse("released when the session ends", created.getValue(WifiLocks.Mode.HIGH_PERF).held)
        transport.stop()
        assertEquals(0, locks.heldCount)
    }

    private fun destination(saved: SavedHost) = WifiDestination(saved.pin, saved.peerId, saved.endpoints, saved.label)
}
