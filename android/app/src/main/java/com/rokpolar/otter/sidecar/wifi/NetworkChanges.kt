package com.rokpolar.otter.sidecar.wifi

import android.content.Context
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.net.Network
import android.net.NetworkRequest
import android.os.Handler
import android.os.Looper
import java.net.NetworkInterface
import java.util.Collections

/** Include tethering interfaces even when Android exposes no client Wi-Fi Network. */
internal class NetworkChanges(context: Context, private val changed: () -> Unit) :
    ConnectivityManager.NetworkCallback() {
    private val manager = context.getSystemService(ConnectivityManager::class.java)
    private val main = Handler(Looper.getMainLooper())
    private var running = false
    private var registered = false
    private var previous = emptySet<String>()
    // Tethering can gain or lose an address without a ConnectivityManager callback.
    private val refresh = object : Runnable {
        override fun run() {
            if (!running) return
            main.postDelayed(this, 3000)
            val next = snapshot()
            if (next != previous) {
                previous = next
                changed()
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun snapshot(): Set<String> = runCatching {
        val routes = manager.allNetworks.map { it.networkHandle.toString() }
        val addresses = Collections.list(NetworkInterface.getNetworkInterfaces()).flatMap { nic ->
            Collections.list(nic.inetAddresses).map { "${nic.name}/${it.hostAddress}" }
        }
        (routes + addresses).toSet()
    }.getOrDefault(previous)

    fun start() {
        if (running) return
        running = true
        main.postDelayed(refresh, 3000)
        previous = snapshot()
        registered = runCatching {
            manager.registerNetworkCallback(NetworkRequest.Builder().build(), this, main)
        }.isSuccess
    }

    fun stop() {
        running = false
        if (registered) manager.unregisterNetworkCallback(this)
        registered = false
        main.removeCallbacks(refresh)
    }

    private fun schedule() {
        if (!running) return
        main.removeCallbacks(refresh)
        main.postDelayed(refresh, 300)
    }

    override fun onAvailable(network: Network) = schedule()
    override fun onLost(network: Network) = schedule()
    override fun onLinkPropertiesChanged(network: Network, linkProperties: LinkProperties) = schedule()
}
