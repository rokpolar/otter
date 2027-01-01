package com.rokpolar.otter.sidecar.wifi

import com.rokpolar.otter.sidecar.wifi.WifiContract.Json
import java.io.DataInputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Socket
import java.security.SecureRandom
import java.util.concurrent.atomic.AtomicBoolean
import javax.net.SocketFactory
import javax.net.ssl.SSLException
import javax.net.ssl.SSLSocket

/**
 * Why a Wi-Fi attempt ended before `session_ready` (docs/WIFI-PROTOCOL.md, error codes).
 * [terminal] failures stop automatic retries; the rest are retried, after [retryAfterMs] if set.
 */
class WifiFailure(val kind: Kind, val retryAfterMs: Long? = null, cause: Throwable? = null) :
    IOException(kind.name, cause) {
    enum class Kind(val code: String?, val terminal: Boolean) {
        PIN_MISMATCH(null, true),
        REVOKED("revoked", true),
        INVALID_PROOF("invalid_proof", true),
        INCOMPATIBLE_VERSION("incompatible_version", true),
        PROTOCOL_ERROR("protocol_error", true),
        INVALID_TOKEN("invalid_token", true),
        EXPIRED_INVITATION("expired_invitation", true),
        REJECTED("rejected", true),
        BUSY("busy", false),
        RATE_LIMITED("rate_limited", false),
        /** No endpoint answered, the connection dropped, or a stage timed out. */
        UNREACHABLE(null, false),
        /** The Keystore can't open the saved secret right now; the record is kept for the next try. */
        KEYSTORE_UNAVAILABLE(null, false),
        /** The saved secret can never be opened again; the record is kept until the user removes it. */
        KEYSTORE_CORRUPTED(null, true),
    }

    val terminal: Boolean
        get() = kind.terminal

    companion object {
        fun fromCode(code: String, retryAfterMs: Long?): WifiFailure =
            WifiFailure(Kind.entries.firstOrNull { it.code == code } ?: Kind.PROTOCOL_ERROR, retryAfterMs)
    }
}

/**
 * Socket factories to try, in order. Android puts the active client Wi-Fi/Ethernet network first
 * (so a VPN or cellular default route can't capture local traffic), then the default factory,
 * which also reaches a computer on this tablet's own hotspot.
 */
fun interface WifiRoutes {
    fun factories(): List<SocketFactory>
}

/** One TLS connection to a host, before or after authentication. */
class AuthChannel internal constructor(
    val socket: SSLSocket,
    val endpoint: WifiContract.Endpoint,
    private val raw: Socket = socket,
) : AutoCloseable {
    private val input = DataInputStream(socket.inputStream)
    private val output = DeadlineOutput(socket.outputStream) { runCatching { raw.close() } }

    var features = 0
        private set

    fun exchangePrefaces() {
        write(WifiContract.preface(WifiContract.KNOWN_FEATURES))
        val preface = ByteArray(WifiContract.PREFACE_SIZE).also { input.readFully(it) }
        features = WifiContract.parsePreface(preface).features
    }

    fun send(message: Map<String, Json>) = write(WifiContract.encodeMessage(message))

    /** The next message; a host `error` becomes a [WifiFailure]. */
    fun receive(): Map<String, Json> {
        val header = ByteArray(4).also { input.readFully(it) }
        val length =
            (header[0].toLong() and 0xFF) or
                ((header[1].toLong() and 0xFF) shl 8) or
                ((header[2].toLong() and 0xFF) shl 16) or
                ((header[3].toLong() and 0xFF) shl 24)
        val body = ByteArray(WifiContract.checkFrameLength(length)).also { input.readFully(it) }
        val message = WifiContract.parseMessage(body)
        if (message["type"] == Json.Str("error")) {
            throw WifiFailure.fromCode(
                (message["code"] as Json.Str).value,
                (message["retry_after_ms"] as? Json.Num)?.value,
            )
        }
        return message
    }

    fun expect(type: String): Map<String, Json> {
        val message = receive()
        if (message["type"] != Json.Str(type)) throw WifiFailure(WifiFailure.Kind.PROTOCOL_ERROR)
        return message
    }

    private fun write(data: ByteArray) {
        output.write(data)
        output.flush()
    }

    val streams: Pair<InputStream, OutputStream>
        get() = input to output

    override fun close() = runCatching { socket.close() }.let {}
}

/**
 * The tablet side of docs/WIFI-PROTOCOL.md: pinned TLS 1.3 dial, pairing with recovery, and the
 * reconnect proof. Blocking; [cancel] closes the open socket from any thread.
 */
class WifiClient(
    private val store: HostTrustStore,
    private val routes: WifiRoutes = WifiRoutes { listOf(SocketFactory.getDefault()) },
    private val connectTimeoutMs: Int = 3_000,
    private val stageTimeoutMs: Int = 10_000,
    private val approvalTimeoutMs: Long = 125_000,
    private val clock: () -> Long = System::currentTimeMillis,
    private val random: SecureRandom = SecureRandom(),
) {
    private val cancelled = AtomicBoolean(false)
    @Volatile private var open: Socket? = null

    fun cancel() {
        cancelled.set(true)
        open?.let { runCatching { it.close() } }
    }

    /**
     * Dials [endpoints] in order on each route until TLS verifies [pin]. A pin mismatch at one
     * address may just be another device on a reused IP, so the next candidates are still tried;
     * it is reported only if no candidate succeeds.
     *
     * With a [feed], addresses that discovery finds meanwhile are dialed next (ahead of older
     * saved ones), and once the saved ones are used up the dial waits for more until
     * [discoveryWaitMs] after it began.
     */
    fun dial(
        pin: ByteArray,
        endpoints: List<WifiContract.Endpoint>,
        feed: CandidateFeed? = null,
        discoveryWaitMs: Long = DISCOVERY_WAIT_MS,
    ): AuthChannel = dialWithTrust(SpkiPinTrustManager(pin), endpoints, feed, discoveryWaitMs)

    private fun dialWithTrust(
        trust: SpkiPinTrustManager,
        endpoints: List<WifiContract.Endpoint>,
        feed: CandidateFeed? = null,
        discoveryWaitMs: Long = DISCOVERY_WAIT_MS,
    ): AuthChannel {
        var failure: WifiFailure? = null
        val queue = ArrayDeque(endpoints)
        val tried = HashSet<WifiContract.Endpoint>()
        val deadline = System.nanoTime() + discoveryWaitMs * 1_000_000
        while (true) {
            if (feed != null) {
                generateSequence { feed.poll() }.toList().asReversed().forEach(queue::addFirst)
            }
            val endpoint = queue.removeFirstOrNull() ?: feed?.let { awaitCandidate(it, deadline) } ?: break
            if (!tried.add(endpoint)) continue
            for (factory in routes.factories()) {
                if (cancelled.get()) throw WifiFailure(WifiFailure.Kind.UNREACHABLE)
                try {
                    return connect(factory, trust, endpoint)
                } catch (e: IOException) {
                    val mismatch = generateSequence<Throwable>(e) { it.cause }.any { it is PinMismatchException }
                    if (mismatch) {
                        failure = WifiFailure(WifiFailure.Kind.PIN_MISMATCH, cause = e)
                        break // same address, same answer on any route
                    }
                    if (failure == null) failure = WifiFailure(WifiFailure.Kind.UNREACHABLE, cause = e)
                }
            }
        }
        throw failure ?: WifiFailure(WifiFailure.Kind.UNREACHABLE)
    }

    private fun awaitCandidate(feed: CandidateFeed, deadline: Long): WifiContract.Endpoint? {
        while (!cancelled.get()) {
            val left = (deadline - System.nanoTime()) / 1_000_000
            if (left <= 0) return null
            feed.await(minOf(left, 100))?.let { return it }
        }
        throw WifiFailure(WifiFailure.Kind.UNREACHABLE)
    }

    private fun connect(factory: SocketFactory, trust: SpkiPinTrustManager, endpoint: WifiContract.Endpoint): AuthChannel {
        val plain = factory.createSocket()
        open = plain
        try {
            if (cancelled.get()) throw IOException("cancelled")
            plain.tcpNoDelay = true
            // Literal addresses only (the endpoint grammar forbids names), so no DNS lookup happens.
            plain.connect(InetSocketAddress(InetAddress.getByName(endpoint.host), endpoint.port), connectTimeoutMs)
            val tls =
                trust.context()
                    .socketFactory
                    .createSocket(plain, endpoint.host, endpoint.port, true) as SSLSocket
            if (cancelled.get()) throw IOException("cancelled")
            SpkiPinTrustManager.restrict(tls).soTimeout = stageTimeoutMs
            tls.startHandshake()
            if (tls.session.protocol != "TLSv1.3") throw SSLException("not TLS 1.3")
            if (cancelled.get()) throw IOException("cancelled")
            return AuthChannel(tls, endpoint, plain)
        } catch (e: IOException) {
            runCatching { plain.close() }
            throw e
        }
    }

    /**
     * Pairs with the computer in [invitation]. The credentials are saved as pending before
     * `pair_request` is sent; `pair_accepted` promotes them. If the connection drops before the
     * answer, the request is repeated (idempotent while the invitation is reserved for us); once
     * the host reports the invitation spent, a `connect_request` with the pending credentials
     * shows whether the host committed them.
     */
    fun pair(invitation: WifiContract.Invitation, tabletLabel: String): SavedHost {
        val pin = invitation.pin
        val peerId = ByteArray(16).also(random::nextBytes)
        val secret = ByteArray(32).also(random::nextBytes)
        val request =
            WifiContract.message(
                "pair_request",
                "invitation_id" to Json.Str(WifiContract.base64url(invitation.id)),
                "token" to Json.Str(WifiContract.base64url(invitation.token)),
                "peer_id" to Json.Str(WifiContract.base64url(peerId)),
                "secret" to Json.Str(WifiContract.base64url(secret)),
                "label" to Json.Str(WifiContract.checkLabel(tabletLabel)),
            )
        return completePair(pin, peerId, invitation.endpoints, secret, invitation.label) { request }
    }

    /** Observe once. A retry must authenticate the entire same SPKI, even for manual IP entry. */
    fun pairWithCode(
        endpoints: List<WifiContract.Endpoint>,
        expectedHostHint: ByteArray?,
        code: String,
        label: String,
        hostLabel: String = endpoints.first().host,
    ): SavedHost {
        require(code.length == 6 && code.all { it in '0'..'9' })
        val tablet = Json.Str(WifiContract.checkLabel(label))
        val name = WifiContract.checkLabel(hostLabel)
        // Never send a low-entropy proof to a public address supplied by discovery or manual input.
        val local = endpoints.filter {
            val address = InetAddress.getByName(WifiContract.parseEndpoint(it.toString()).host)
            address.isLoopbackAddress || address.isLinkLocalAddress || address.isSiteLocalAddress ||
                (address.address.size == 16 && (address.address[0].toInt() and 0xfe) == 0xfc)
        }
        if (local.isEmpty()) throw WifiFailure(WifiFailure.Kind.UNREACHABLE)
        val observer = SpkiPinTrustManager.observing(expectedHostHint)
        return dialWithTrust(observer, local).use { first ->
            val pin = observer.observedPin ?: throw WifiFailure(WifiFailure.Kind.PIN_MISMATCH)
            val peerId = ByteArray(16).also(random::nextBytes)
            val secret = ByteArray(32).also(random::nextBytes)
            val peer = Json.Str(WifiContract.base64url(peerId))
            completePair(pin, peerId, local, secret, name, first) { channel ->
                channel.send(WifiContract.message("pin_pair_start", "peer_id" to peer))
                val challenge = channel.expect("challenge")
                val session = WifiContract.decodeBase64url((challenge["session_id"] as Json.Str).value, 16)
                val nonce = WifiContract.decodeBase64url((challenge["nonce"] as Json.Str).value, 32)
                val mac = WifiContract.pinMac(code, pin, peerId, session, nonce)
                WifiContract.message(
                    "pin_pair_request",
                    "peer_id" to peer,
                    "label" to tablet,
                    "secret" to Json.Str(WifiContract.base64url(secret)),
                    "mac" to Json.Str(WifiContract.base64url(mac)),
                )
            }
        }
    }

    private fun completePair(
        pin: ByteArray,
        peerId: ByteArray,
        endpoints: List<WifiContract.Endpoint>,
        secret: ByteArray,
        hostLabel: String,
        initial: AuthChannel? = null,
        request: (AuthChannel) -> Map<String, Json>,
    ): SavedHost {
        var rollback: (() -> Unit)? = null
        var first = initial
        val deadline = clock() + approvalTimeoutMs
        var sent = false
        var reserved = false // the host answered pair_pending at least once
        val neverCommitted = { WifiFailure(if (reserved) WifiFailure.Kind.REJECTED else WifiFailure.Kind.EXPIRED_INVITATION) }
        try {
            while (true) {
                try {
                    (first ?: dial(pin, endpoints)).use { channel ->
                        first = null
                        channel.exchangePrefaces()
                        val message = request(channel)
                        if (rollback == null) rollback = store.stagePairing(pin, peerId, secret, hostLabel, endpoints)
                        channel.send(message)
                        sent = true
                        channel.expect("pair_pending")
                        reserved = true
                        // The user decides on the computer; the host answers by invitation expiry.
                        channel.socket.soTimeout = (deadline - clock()).coerceIn(1, approvalTimeoutMs).toInt()
                        channel.expect("pair_accepted")
                    }
                    // Null if another pairing replaced this one meanwhile: that one isn't ours to report.
                    return store.promote(pin, peerId) ?: throw WifiFailure(WifiFailure.Kind.REVOKED)
                } catch (failure: WifiFailure) {
                    if (failure.kind == WifiFailure.Kind.EXPIRED_INVITATION && sent) {
                        return recover(pin, peerId, rollback) ?: throw neverCommitted()
                    }
                    if (failure.kind != WifiFailure.Kind.UNREACHABLE || !sent) throw failure
                } catch (e: WifiContract.ContractException) {
                    throw WifiFailure(contractKind(e), cause = e)
                } catch (e: IOException) {
                    if (!sent) throw WifiFailure(WifiFailure.Kind.UNREACHABLE, cause = e)
                }
                // Sent but no answer: the reservation outlives the connection, so ask again.
                if (cancelled.get() || clock() >= deadline) {
                    return recover(pin, peerId, rollback) ?: throw WifiFailure(WifiFailure.Kind.UNREACHABLE)
                }
                Thread.sleep(RETRY_PAUSE_MS)
            }
        } catch (failure: WifiFailure) {
            // Credentials the host never saw, or any definite answer, are dropped. A lost connection
            // or a Keystore failure after sending says nothing about whether the host committed
            // them, so they are kept. After a lost connection (or a cancel or timeout) that is only
            // needed without an earlier pairing (hosts go on accepting that one), or if the Keystore
            // already kept [recover] from asking.
            val undecided =
                when (failure.kind) {
                    WifiFailure.Kind.UNREACHABLE -> !canDrop(pin, peerId)
                    WifiFailure.Kind.KEYSTORE_UNAVAILABLE,
                    WifiFailure.Kind.KEYSTORE_CORRUPTED -> true
                    else -> false
                }
            if (!sent || !undecided) rollback?.invoke()
            throw failure
        }
    }

    /** False if the file can't be read, so the pending credentials are kept to be safe. */
    private fun canDrop(pin: ByteArray, peerId: ByteArray) =
        runCatching {
                store.findCommitted(pin) != null &&
                    store.findRecoverable(pin)?.peerId?.contentEquals(peerId) != true
            }
            .getOrDefault(false)

    /**
     * Probes the pending credentials: a verified proof (`session_ready`, or `busy`, which hosts
     * send only after the proof checks out) means the host committed them; `revoked` means it
     * did not. Returns the promoted host, or null when the host never committed; [rollback] has
     * then dropped them, leaving the pairing that this attempt was going to replace.
     *
     * Nothing retries a pairing once it has failed, so a Keystore that can't open the secret right
     * now is given a few more tries here. The credentials are marked at the first such failure, so
     * that [authenticate] can still settle them later, even after a restart.
     */
    private fun recover(pin: ByteArray, peerId: ByteArray, rollback: (() -> Unit)?): SavedHost? {
        val pending = store.find(pin, peerId) ?: return null
        var attempt = 1
        while (true) {
            try {
                authenticate(pending, forgetRevoked = false).close()
                return store.find(pin, peerId)?.takeIf { it.committed }
            } catch (failure: WifiFailure) {
                if (failure.kind == WifiFailure.Kind.KEYSTORE_UNAVAILABLE ||
                    failure.kind == WifiFailure.Kind.KEYSTORE_CORRUPTED
                ) {
                    runCatching { store.keepForRecovery(pin, peerId) } // the Keystore failure is what matters
                }
                when (failure.kind) {
                    WifiFailure.Kind.BUSY -> return store.promote(pin, peerId)
                    WifiFailure.Kind.REVOKED -> {
                        rollback?.invoke()
                        return null
                    }
                    WifiFailure.Kind.KEYSTORE_UNAVAILABLE ->
                        if (cancelled.get() || attempt++ >= RECOVERY_ATTEMPTS) throw failure
                    else -> throw failure
                }
            }
            Thread.sleep(RETRY_PAUSE_MS) // after a cancel meanwhile, the next dial gives up at once
        }
    }

    /**
     * `connect_request` → `challenge` → `proof` → `session_ready`. The secret is read only after
     * TLS has verified the pin. A pending record is promoted by its first successful proof, and a
     * `revoked` answer deletes the saved trust (docs/WIFI-PROTOCOL.md), but never a newer pairing
     * with the same computer.
     *
     * If a pairing doesn't work (`revoked`, or its secret is lost) and another one was kept for
     * recovery, that one is tried before giving up. Both stay saved until the host has
     * answered, so a dropped connection in between only means trying again.
     */
    fun authenticate(host: SavedHost, feed: CandidateFeed? = null, forgetRevoked: Boolean = true): AuthChannel {
        val channel = dial(host.pin, host.endpoints, feed)
        try {
            return prove(host, channel)
        } catch (failure: WifiFailure) {
            val revoked = failure.kind == WifiFailure.Kind.REVOKED
            if (!forgetRevoked || (!revoked && failure.kind != WifiFailure.Kind.KEYSTORE_CORRUPTED)) throw failure
            val recovered =
                store.findRecoverable(host.pin)
                    ?.takeIf { !it.peerId.contentEquals(host.peerId) }
                    ?.let { settle(it, channel.endpoint) }
            if (recovered != null) {
                // Connected: failing to clean up the revoked record mustn't lose the open channel.
                if (revoked) runCatching { store.forget(host.pin, host.peerId) }
                return recovered
            }
            if (revoked) store.forget(host.pin, host.peerId)
            throw failure
        }
    }

    /** Connects with a pairing kept for recovery, or forgets it and returns null if the host never committed it. */
    private fun settle(kept: SavedHost, reached: WifiContract.Endpoint): AuthChannel? {
        try {
            return prove(kept, dial(kept.pin, listOf(reached) + kept.endpoints))
        } catch (failure: WifiFailure) {
            when (failure.kind) {
                WifiFailure.Kind.REVOKED -> {
                    store.forget(kept.pin, kept.peerId)
                    return null
                }
                // Sent only after the proof checks out, so the host did commit it.
                WifiFailure.Kind.BUSY -> store.promote(kept.pin, kept.peerId)
                else -> Unit
            }
            throw failure
        }
    }

    /** The exchange of [authenticate] on an open [channel], which is closed if it fails. */
    private fun prove(host: SavedHost, channel: AuthChannel): AuthChannel {
        try {
            channel.exchangePrefaces()
            val secret =
                when (val lookup = store.readSecret(host)) {
                    is HostTrustStore.SecretLookup.Found -> lookup.secret
                    HostTrustStore.SecretLookup.Missing -> throw WifiFailure(WifiFailure.Kind.REVOKED)
                    is HostTrustStore.SecretLookup.TransientError ->
                        throw WifiFailure(WifiFailure.Kind.KEYSTORE_UNAVAILABLE, cause = lookup.cause)
                    is HostTrustStore.SecretLookup.PermanentError ->
                        throw WifiFailure(WifiFailure.Kind.KEYSTORE_CORRUPTED, cause = lookup.cause)
                }
            channel.send(
                WifiContract.message("connect_request", "peer_id" to Json.Str(WifiContract.base64url(host.peerId)))
            )
            val challenge = channel.expect("challenge")
            val sessionId = WifiContract.decodeBase64url((challenge["session_id"] as Json.Str).value, 16)
            val nonce = WifiContract.decodeBase64url((challenge["nonce"] as Json.Str).value, 32)
            val mac = WifiContract.proofMac(secret, host.pin, host.peerId, sessionId, nonce)
            secret.fill(0)
            channel.send(WifiContract.message("proof", "mac" to Json.Str(WifiContract.base64url(mac))))
            channel.expect("session_ready")
            channel.socket.soTimeout = 0 // the video session has its own deadlines
            if (!host.committed && store.promote(host.pin, host.peerId) == null) {
                throw WifiFailure(WifiFailure.Kind.REVOKED) // removed or replaced on this tablet meanwhile
            }
            store.markConnected(host.pin, host.peerId, channel.endpoint, clock())
            return channel
        } catch (failure: WifiFailure) {
            channel.close()
            throw failure
        } catch (e: WifiContract.ContractException) {
            channel.close()
            throw WifiFailure(contractKind(e), cause = e)
        } catch (e: IOException) {
            channel.close()
            throw WifiFailure(WifiFailure.Kind.UNREACHABLE, cause = e)
        }
    }

    private fun contractKind(e: WifiContract.ContractException) =
        if (e.code == "incompatible_version") WifiFailure.Kind.INCOMPATIBLE_VERSION else WifiFailure.Kind.PROTOCOL_ERROR

    private companion object {
        const val RETRY_PAUSE_MS = 1_000L

        /** How often [recover] tries while the Keystore is unavailable. */
        const val RECOVERY_ATTEMPTS = 5

        /** OTDC probes go out at 0, 1 and 3 s; replies and mDNS usually land well before 5 s. */
        const val DISCOVERY_WAIT_MS = 5_000L
    }
}
