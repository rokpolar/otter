package com.rokpolar.otter.sidecar.transport

import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.session.WifiDestination
import com.rokpolar.otter.sidecar.wifi.AuthChannel
import com.rokpolar.otter.sidecar.wifi.CandidateFeed
import com.rokpolar.otter.sidecar.wifi.HostTrustStore
import com.rokpolar.otter.sidecar.wifi.WifiClient
import com.rokpolar.otter.sidecar.wifi.WifiFailure
import com.rokpolar.otter.sidecar.wifi.WifiLocks
import java.io.InputStream
import java.io.OutputStream
import java.util.concurrent.atomic.AtomicBoolean

/**
 * One authenticated Wi-Fi connection to a saved computer (docs/WIFI-PROTOCOL.md): pinned TLS 1.3,
 * prefaces, `connect_request`/`proof`, then `session_ready` hands the streams to the video
 * session. [start] blocks on the session-control thread until authenticated or failed; [stop]
 * closes the socket from any thread. A failure is kept in [openFailure] for `ConnectionPolicy`.
 *
 * Wi-Fi locks are held from `session_ready` until the session ends or the transport stops.
 */
class WifiClientTransport(
    private val destination: WifiDestination,
    private val store: HostTrustStore,
    private val newClient: () -> WifiClient,
    private val locks: WifiLocks?,
    /** Tier 2 discovery for the saved pin, run alongside the dial of the saved addresses. */
    private val discovery: ((ByteArray, CandidateFeed) -> AutoCloseable)? = null,
) : ClientTransport {
    private val stopped = AtomicBoolean(false)
    @Volatile private var client: WifiClient? = null
    @Volatile private var channel: AuthChannel? = null

    @Volatile
    override var openFailure: WifiFailure? = null
        private set

    override val wifiFeatures: Int get() = channel?.features ?: 0

    override fun start(onConnected: (InputStream, OutputStream) -> Thread?): Boolean {
        // Recovering a later pairing replaces the one this destination was made from.
        val host =
            store.find(destination.hostPin, destination.peerId) ?: store.findCommitted(destination.hostPin)
        if (host == null) {
            openFailure = WifiFailure(WifiFailure.Kind.REVOKED)
            return false
        }
        val attempt = newClient()
        client = attempt
        if (stopped.get()) return false
        val feed = discovery?.let { CandidateFeed() }
        val search = feed?.let { runCatching { discovery?.invoke(host.pin, it) }.getOrNull() }
        val authenticated =
            try {
                attempt.authenticate(host, feed)
            } catch (failure: WifiFailure) {
                openFailure = failure
                if (!stopped.get()) Diagnostics.warn(TAG, "Wi-Fi connect to ${host.label} failed: ${failure.kind}")
                return false
            } finally {
                runCatching { search?.close() }
            }
        channel = authenticated
        if (stopped.get()) {
            authenticated.close()
            return false
        }
        Diagnostics.info(TAG, "Wi-Fi session ready with ${host.label}")
        locks?.acquire()
        val (input, output) = authenticated.streams
        val session =
            try {
                onConnected(input, output)
            } catch (e: RuntimeException) {
                stop()
                throw e
            }
        if (session == null) {
            stop()
        } else {
            Thread({
                    try {
                        session.join()
                    } finally {
                        locks?.release()
                    }
                }, "OtterWifiLocks")
                .apply { isDaemon = true }
                .start()
        }
        return true
    }

    override fun stop() {
        stopped.set(true)
        client?.cancel()
        channel?.close()
        locks?.release()
    }

    override fun awaitStopped() = true

    private companion object {
        const val TAG = "Otter.Wifi"
    }
}
