package com.rokpolar.otter.sidecar.wifi

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import javax.net.SocketFactory

/** One platform Wi-Fi lock, wrapped so JVM tests can fake it. */
interface WifiLockHandle {
    fun acquire()

    fun release()
}

/**
 * Keeps the Wi-Fi radio out of power save while a Wi-Fi session streams: a high-performance and
 * a low-latency lock, both non-reference-counted, so repeated acquire and release are safe.
 * A device that refuses a lock (`SecurityException`, missing radio) still streams; the outcome
 * is recorded in [Diagnostics].
 */
class WifiLocks(private val create: (Mode) -> WifiLockHandle?) {
    enum class Mode {
        HIGH_PERF,
        LOW_LATENCY,
    }

    private val held = mutableListOf<WifiLockHandle>()

    /** Returns e.g. "HIGH_PERF=held LOW_LATENCY=denied" for diagnostics. */
    @Synchronized
    fun acquire(): String {
        release()
        val status =
            Mode.entries.joinToString(" ") { mode ->
                val result =
                    try {
                        val lock = create(mode)
                        if (lock == null) {
                            "unavailable"
                        } else {
                            lock.acquire()
                            held += lock
                            "held"
                        }
                    } catch (e: SecurityException) {
                        Diagnostics.warn(TAG, "Wi-Fi lock $mode denied", e)
                        "denied"
                    } catch (e: RuntimeException) {
                        Diagnostics.warn(TAG, "Wi-Fi lock $mode failed", e)
                        "failed"
                    }
                "$mode=$result"
            }
        Diagnostics.info(TAG, "Wi-Fi locks: $status")
        return status
    }

    @Synchronized
    fun release() {
        held.forEach { runCatching { it.release() } }
        held.clear()
    }

    val heldCount: Int
        @Synchronized get() = held.size

    companion object {
        private const val TAG = "Otter.Wifi"

        fun android(context: Context): WifiLocks {
            val manager = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
            return WifiLocks { mode ->
                val platformMode =
                    when (mode) {
                        @Suppress("DEPRECATION")
                        Mode.HIGH_PERF -> WifiManager.WIFI_MODE_FULL_HIGH_PERF
                        Mode.LOW_LATENCY -> WifiManager.WIFI_MODE_FULL_LOW_LATENCY
                    }
                manager?.createWifiLock(platformMode, "Otter:$mode")?.let { lock ->
                    lock.setReferenceCounted(false)
                    object : WifiLockHandle {
                        override fun acquire() = lock.acquire()

                        override fun release() {
                            if (lock.isHeld) lock.release()
                        }
                    }
                }
            }
        }
    }
}

/**
 * Android routing for Wi-Fi sessions. When a client Wi-Fi or Ethernet network is up, sockets are
 * bound to it so a VPN or the cellular default can't carry local traffic; the default factory
 * follows, which reaches a computer on this tablet's own hotspot (no client network then).
 * Nothing is gated on `TRANSPORT_WIFI` alone: Ethernet and tethering work too.
 */
class LocalNetworkRoutes(context: Context) : WifiRoutes {
    private val connectivity =
        context.applicationContext.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager

    override fun factories(): List<SocketFactory> {
        @Suppress("DEPRECATION") // allNetworks: the one-shot query this needs; no callback state
        val local =
            connectivity.allNetworks.firstOrNull { network ->
                val caps = connectivity.getNetworkCapabilities(network) ?: return@firstOrNull false
                !caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN) &&
                    (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ||
                        caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET))
            }
        return listOfNotNull(local?.socketFactory, SocketFactory.getDefault())
    }
}
