package com.rokpolar.otter.sidecar.wifi

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import android.os.Build
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import java.io.IOException
import java.net.DatagramPacket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.MulticastSocket
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Tier 2 discovery for one saved computer while it is being dialed: mDNS (`_otter._tcp` through
 * [NsdManager]), OTDC PROBE/REPLY, and OTDC ANNOUNCE heard on the group. Candidates whose host
 * hint (the first 8 pin bytes) differs from the saved pin are skipped; the rest are only hints
 * and go to the pinned dial. A [WifiManager.MulticastLock] is held while it runs, if the system
 * allows one.
 */
class HostDiscovery(context: Context) {
    private val app = context.applicationContext

    /** Starts discovering [pin]'s computer into [feed]; close the result to stop everything. */
    fun start(pin: ByteArray, feed: CandidateFeed): AutoCloseable {
        val hint = pin.copyOf(8)
        return browse { computer ->
            if (computer.hint.contentEquals(hint)) feed.offer(computer.endpoint.host, computer.endpoint.port)
        }
    }

    class Computer(val hint: ByteArray, val label: String, val endpoint: WifiContract.Endpoint, val pairingOpen: Boolean) {
        val id: String = WifiContract.base64url(hint)
    }

    fun browse(onHost: (Computer) -> Unit): AutoCloseable {
        val run = Run(onHost)
        run.start()
        return run
    }

    private inner class Run(private val onHost: (Computer) -> Unit) : AutoCloseable {
        private val closed = AtomicBoolean(false)
        private val prober = OtdcProber()
        private var lock: WifiManager.MulticastLock? = null
        @Volatile private var announceSocket: MulticastSocket? = null
        @Volatile private var nsd: NsdManager? = null
        private var nsdListener: NsdManager.DiscoveryListener? = null
        private val toResolve = ConcurrentLinkedQueue<NsdServiceInfo>()
        private val resolving = AtomicBoolean(false)

        fun start() {
            lock = acquireMulticastLock()
            Thread({ prober.run { reply, source -> offer(reply, source) } }, "OtterOtdcProbe")
                .apply { isDaemon = true }
                .start()
            Thread({ listenForAnnounces() }, "OtterOtdcAnnounce").apply { isDaemon = true }.start()
            startNsd()
        }

        private fun offer(discovery: WifiContract.Discovery, source: InetAddress) {
            if (closed.get() || source !is Inet4Address) return
            onHost(Computer(discovery.hostHint, discovery.label,
                WifiContract.Endpoint(source.hostAddress ?: return, discovery.tcpPort), discovery.pairingOpen))
        }

        private fun listenForAnnounces() {
            val socket =
                try {
                    MulticastSocket(null as java.net.SocketAddress?).apply {
                        reuseAddress = true
                        bind(InetSocketAddress(WifiContract.DISCOVERY_PORT))
                        @Suppress("DEPRECATION") joinGroup(InetAddress.getByName(WifiContract.DISCOVERY_GROUP))
                        soTimeout = 500
                    }
                } catch (e: IOException) {
                    Diagnostics.info(TAG, "Discovery announcements unavailable: ${e.javaClass.simpleName}")
                    return
                }
            announceSocket = socket
            val buffer = ByteArray(WifiContract.MAX_DISCOVERY_DATAGRAM + 1)
            try {
                while (!closed.get()) {
                    val packet = DatagramPacket(buffer, buffer.size)
                    try {
                        socket.receive(packet)
                    } catch (_: java.net.SocketTimeoutException) {
                        continue
                    }
                    val announce = WifiContract.Discovery.parse(packet.data.copyOf(packet.length)) ?: continue
                    if (announce.kind == WifiContract.DiscoveryKind.ANNOUNCE) offer(announce, packet.address)
                }
            } catch (_: IOException) {
                // Closed.
            } finally {
                socket.close()
            }
        }

        private fun startNsd() {
            val manager = app.getSystemService(Context.NSD_SERVICE) as? NsdManager ?: return
            val listener =
                object : NsdManager.DiscoveryListener {
                    override fun onServiceFound(info: NsdServiceInfo) {
                        toResolve.add(info)
                        resolveNext()
                    }

                    override fun onServiceLost(info: NsdServiceInfo) = Unit

                    override fun onDiscoveryStarted(serviceType: String) = Unit

                    override fun onDiscoveryStopped(serviceType: String) = Unit

                    override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {
                        Diagnostics.info(TAG, "mDNS discovery unavailable ($errorCode)")
                    }

                    override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) = Unit
                }
            try {
                // Set first: a service can be found before discoverServices returns.
                nsd = manager
                manager.discoverServices(SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, listener)
                nsdListener = listener
            } catch (e: RuntimeException) {
                nsd = null
                Diagnostics.info(TAG, "mDNS discovery unavailable: ${e.javaClass.simpleName}")
            }
        }

        /** Before Android 14, NsdManager resolves one service at a time. */
        private fun resolveNext() {
            if (closed.get() || !resolving.compareAndSet(false, true)) return
            val info = toResolve.poll()
            val manager = nsd
            if (info == null || manager == null) {
                resolving.set(false)
                // One added after the poll saw `resolving` still set and left it to this call.
                if (manager != null && toResolve.isNotEmpty()) resolveNext()
                return
            }
            val done = {
                resolving.set(false)
                resolveNext()
            }
            try {
                @Suppress("DEPRECATION")
                manager.resolveService(
                    info,
                    object : NsdManager.ResolveListener {
                        override fun onResolveFailed(info: NsdServiceInfo, errorCode: Int) = done()

                        override fun onServiceResolved(info: NsdServiceInfo) {
                            accept(info)
                            done()
                        }
                    },
                )
            } catch (_: RuntimeException) {
                done()
            }
        }

        private fun accept(info: NsdServiceInfo) {
            val txtHint = info.attributes["hint"]?.toString(Charsets.US_ASCII) ?: return
            if (!txtHint.matches(Regex("[0-9a-fA-F]{16}")) || info.port !in 1..65535) return
            val hint = ByteArray(8) { txtHint.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
            val label = runCatching { WifiContract.checkLabel(info.serviceName) }.getOrNull() ?: return
            val pairing = info.attributes["pair"]?.toString(Charsets.US_ASCII) == "1"
            val addresses =
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                    info.hostAddresses
                } else {
                    @Suppress("DEPRECATION") listOfNotNull(info.host)
                }
            // Link-local IPv6 needs a zone the endpoint grammar can't carry; the rest are dialable.
            for (address in addresses) {
                if (address.isLinkLocalAddress) continue
                val endpoint = WifiContract.Endpoint(address.hostAddress?.substringBefore('%') ?: continue, info.port)
                onHost(Computer(hint, label, endpoint, pairing))
            }
        }

        private fun acquireMulticastLock(): WifiManager.MulticastLock? =
            try {
                val wifi = app.getSystemService(Context.WIFI_SERVICE) as? WifiManager
                wifi?.createMulticastLock("otter-discovery")?.apply {
                    setReferenceCounted(false)
                    acquire()
                }
            } catch (_: SecurityException) {
                null
            } catch (_: RuntimeException) {
                null
            }

        override fun close() {
            if (!closed.compareAndSet(false, true)) return
            prober.cancel()
            announceSocket?.close()
            nsdListener?.let { listener -> runCatching { nsd?.stopServiceDiscovery(listener) } }
            nsd = null
            runCatching { lock?.takeIf { it.isHeld }?.release() }
            lock = null
        }
    }

    private companion object {
        const val TAG = "Otter.Discovery"
        const val SERVICE_TYPE = "_otter._tcp"
    }
}
