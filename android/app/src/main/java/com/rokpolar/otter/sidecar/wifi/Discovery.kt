package com.rokpolar.otter.sidecar.wifi

import java.io.IOException
import java.net.DatagramPacket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.MulticastSocket
import java.net.Socket
import java.net.SocketException
import java.net.SocketTimeoutException
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import javax.net.SocketFactory
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.X509TrustManager

/**
 * Addresses that discovery found for one computer while [WifiClient.dial] works through the saved
 * ones. Discovery payloads are untrusted hints: they only add places to dial, and the pinned TLS
 * handshake decides whether the computer there is the saved one.
 */
class CandidateFeed {
    private val queue = LinkedBlockingQueue<WifiContract.Endpoint>()
    private val seen = ConcurrentHashMap.newKeySet<WifiContract.Endpoint>()

    /** Adds [endpoint] once; malformed or repeated ones are dropped. */
    fun offer(host: String, port: Int) {
        val endpoint =
            runCatching {
                    WifiContract.parseEndpoint(if (':' in host) "[$host]:$port" else "$host:$port")
                }
                .getOrNull() ?: return
        if (seen.add(endpoint)) queue.offer(endpoint)
    }

    fun poll(): WifiContract.Endpoint? = queue.poll()

    fun await(timeoutMs: Long): WifiContract.Endpoint? =
        if (timeoutMs <= 0) queue.poll() else queue.poll(timeoutMs, TimeUnit.MILLISECONDS)
}

/**
 * The tablet side of OTDC UDP discovery (docs/WIFI-PROTOCOL.md): PROBE to the group (TTL 1) at
 * 0, 1 and 3 s from one ephemeral socket, REPLYs read on that socket. A REPLY counts only if it
 * echoes this run's request ID; its source address plus `tcpPort` is the candidate. IPv4 only.
 */
class OtdcProber(
    private val targets: List<InetSocketAddress> =
        listOf(InetSocketAddress(WifiContract.DISCOVERY_GROUP, WifiContract.DISCOVERY_PORT)),
    private val scheduleMs: List<Long> = listOf(0, 1_000, 3_000),
    private val listenAfterLastMs: Long = 1_500,
    private val random: SecureRandom = SecureRandom(),
) {
    private val cancelled = AtomicBoolean(false)
    @Volatile private var socket: MulticastSocket? = null

    /** Probes until the schedule ends or [cancel]; [onReply] runs on the calling thread. */
    fun run(onReply: (WifiContract.Discovery, InetAddress) -> Unit) {
        val requestId = ByteArray(8).also(random::nextBytes)
        val probe = WifiContract.Discovery(WifiContract.DiscoveryKind.PROBE, requestId).serialize()
        val opened =
            try {
                MulticastSocket(0).apply {
                    timeToLive = 1
                    soTimeout = 100
                }
            } catch (_: IOException) {
                return
            }
        socket = opened
        if (cancelled.get()) return opened.close()
        val started = System.nanoTime()
        val pending = scheduleMs.sorted().toMutableList()
        val end = (scheduleMs.maxOrNull() ?: 0) + listenAfterLastMs
        val buffer = ByteArray(WifiContract.MAX_DISCOVERY_DATAGRAM + 1)
        try {
            while (!cancelled.get()) {
                val elapsed = (System.nanoTime() - started) / 1_000_000
                if (elapsed >= end) break
                while (pending.isNotEmpty() && pending.first() <= elapsed) {
                    pending.removeAt(0)
                    for (target in targets) {
                        runCatching { opened.send(DatagramPacket(probe, probe.size, target)) }
                    }
                }
                val packet = DatagramPacket(buffer, buffer.size)
                try {
                    opened.receive(packet)
                } catch (_: SocketTimeoutException) {
                    continue
                }
                val reply = WifiContract.Discovery.parse(packet.data.copyOf(packet.length)) ?: continue
                if (reply.kind != WifiContract.DiscoveryKind.REPLY || !reply.requestId.contentEquals(requestId)) {
                    continue
                }
                onReply(reply, packet.address)
            }
        } catch (_: SocketException) {
            // Closed by cancel().
        } finally {
            opened.close()
        }
    }

    fun cancel() {
        cancelled.set(true)
        socket?.close()
    }
}

/**
 * The explicit **Scan local network** action: a TCP connect to the preferred Otter port on every
 * address of the active local `/24`s, with a short timeout and bounded concurrency. It runs only
 * when the user asks and stops at [cancel] within one timeout; there is no background sweep.
 */
class SubnetScanner(
    private val port: Int = WifiContract.PREFERRED_TCP_PORT,
    private val timeoutMs: Int = 300,
    private val concurrency: Int = 32,
    private val socketFactory: SocketFactory = SocketFactory.getDefault(),
) {
    private val cancelled = AtomicBoolean(false)

    init {
        require(timeoutMs in 50..2_000 && concurrency in 1..64)
    }

    /** `.1`–`.254` of at most [LocalPrefixes.MAX_PREFIXES] prefixes, minus [exclude]. */
    fun targets(prefixes: List<Ipv4Prefix>, exclude: Set<String>): List<String> =
        prefixes.distinct().take(LocalPrefixes.MAX_PREFIXES).flatMap { prefix ->
            (1..254).map(prefix::host).filterNot(exclude::contains)
        }

    /**
     * Returns the endpoints that accepted a connection, in the order found; [onFound] is called
     * from worker threads as they appear. Stops early on [cancel].
     */
    fun scan(
        prefixes: List<Ipv4Prefix>,
        exclude: Set<String> = emptySet(),
        onFound: (WifiContract.Endpoint) -> Unit = {},
    ): List<WifiContract.Endpoint> {
        val hosts = targets(prefixes, exclude)
        val next = AtomicInteger(0)
        val found = java.util.Collections.synchronizedList(mutableListOf<WifiContract.Endpoint>())
        val workers =
            List(minOf(concurrency, hosts.size)) {
                Thread({
                        while (!cancelled.get()) {
                            val index = next.getAndIncrement()
                            if (index >= hosts.size) break
                            if (open(hosts[index])) {
                                val endpoint = WifiContract.Endpoint(hosts[index], port)
                                found += endpoint
                                runCatching { onFound(endpoint) }
                            }
                        }
                    }, "OtterScan")
                    .apply {
                        isDaemon = true
                        start()
                    }
            }
        workers.forEach { it.join() }
        return found.toList()
    }

    fun cancel() = cancelled.set(true)

    private fun open(host: String): Boolean =
        try {
            socketFactory.createSocket().use { socket ->
                socket.connect(InetSocketAddress(InetAddress.getByName(host), port), timeoutMs)
                true
            }
        } catch (_: IOException) {
            false
        }
}

/**
 * Reads the SPKI pin a TLS server presents, then aborts the handshake from the trust check, so no
 * application data (and no credential) is sent. Used to tell which saved computer a scanned
 * address belongs to.
 */
object PinProbe {
    fun fetch(
        endpoint: WifiContract.Endpoint,
        timeoutMs: Int = 2_000,
        socketFactory: SocketFactory = SocketFactory.getDefault(),
    ): ByteArray? {
        var pin: ByteArray? = null
        val capture =
            object : X509TrustManager {
                override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
                    pin = chain?.firstOrNull()?.let { runCatching { WifiContract.spkiPin(it.encoded) }.getOrNull() }
                    throw CertificateException("pin probe: stop here")
                }

                override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) =
                    throw CertificateException("not a server")

                override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
            }
        val context = SSLContext.getInstance("TLSv1.3").apply { init(null, arrayOf(capture), null) }
        val plain: Socket = socketFactory.createSocket()
        try {
            plain.connect(InetSocketAddress(InetAddress.getByName(endpoint.host), endpoint.port), timeoutMs)
            plain.soTimeout = timeoutMs
            val tls = context.socketFactory.createSocket(plain, endpoint.host, endpoint.port, true) as SSLSocket
            tls.enabledProtocols = arrayOf("TLSv1.3")
            runCatching { tls.startHandshake() }
            runCatching { tls.close() }
        } catch (_: IOException) {
            // Unreachable or not TLS: no pin.
        } finally {
            runCatching { plain.close() }
        }
        return pin
    }
}

/**
 * Opt-in **Auto-connect to last computer**. An explicit Disconnect/Stop suppresses it until the
 * user connects by hand or the app is launched again; it never runs while a USB link is attached.
 */
class AutoConnect {
    @Volatile
    var suppressed = false
        private set

    fun onLaunch() {
        suppressed = false
    }

    fun onUserStop() {
        suppressed = true
    }

    fun onManualConnect() {
        suppressed = false
    }

    /** The computer to reconnect to now, or null. */
    fun choose(enabled: Boolean, wifiMode: Boolean, usbAttached: Boolean, hosts: List<SavedHost>): SavedHost? {
        if (!enabled || !wifiMode || usbAttached || suppressed) return null
        return hosts.filter { it.committed && it.lastConnectedMillis != null }.maxByOrNull { it.lastConnectedMillis!! }
    }

    companion object {
        /** Per process, so Stop survives screen rotation and returning from settings. */
        val shared = AutoConnect()
    }
}

/** UI-thread discovery state. A multihomed computer is one choice with several possible addresses. */
class PairingTargets {
    private val hosts = linkedMapOf<String, HostDiscovery.Computer>()
    private val addresses = mutableMapOf<String, List<WifiContract.Endpoint>>()
    var selected: String? = null
    val rows get() = hosts.values.sortedByDescending { it.pairingOpen }
    val choice get() = selected?.let(hosts::get) ?: hosts.values.singleOrNull { it.pairingOpen }

    fun clear() {
        hosts.clear()
        addresses.clear()
        selected = null
    }

    fun update(host: HostDiscovery.Computer): Boolean {
        val previous = hosts[host.id]
        if (previous == null && hosts.size >= 32) return false
        val known = addresses[host.id].orEmpty()
        val endpoints = (listOf(host.endpoint) + known).distinct().take(WifiContract.MAX_ENDPOINTS)
        addresses[host.id] = endpoints
        if (previous != null && previous.label == host.label && previous.pairingOpen == host.pairingOpen &&
            host.endpoint in known) return false
        hosts[host.id] = host
        return true
    }

    fun matching(manual: List<WifiContract.Endpoint>) =
        hosts.values.filter { host -> endpoints(host).any { it in manual } }

    fun endpoints(host: HostDiscovery.Computer) = addresses.getValue(host.id)
}
