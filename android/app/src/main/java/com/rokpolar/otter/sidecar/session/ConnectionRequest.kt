package com.rokpolar.otter.sidecar.session

import android.hardware.usb.UsbAccessory as AndroidUsbAccessory
import com.rokpolar.otter.sidecar.wifi.WifiContract

/**
 * What the user (or the system) asked to connect to. [SessionController.open] takes one, keeps it
 * for the whole attempt, and routes retries by its kind, so a failed Wi-Fi attempt never falls back
 * to the ADB listener and a USB attempt never turns into a network dial.
 */
sealed interface ConnectionRequest {
    /** The loopback server that `adb forward` reaches (127.0.0.1:27183). */
    data object UsbAdb : ConnectionRequest

    /** An AOA accessory that Android handed to this app. */
    class UsbAccessory(val accessory: AndroidUsbAccessory) : ConnectionRequest {
        override fun toString() = "UsbAccessory"
    }

    /**
     * A paired computer on the local network. Deliberately carries no Android network handle and is
     * not gated on `NetworkCapabilities.TRANSPORT_WIFI`: the endpoint may sit on client Wi-Fi,
     * Ethernet, or a hotspot/tethering interface this tablet is serving (docs/WIFI-PROTOCOL.md).
     */
    data class Wifi(val destination: WifiDestination, val lowerQuality: Boolean = false) : ConnectionRequest

    companion object {
        /** The USB request for an attached accessory, or the ADB listener when there is none. */
        fun usb(accessory: AndroidUsbAccessory?): ConnectionRequest =
            accessory?.let(::UsbAccessory) ?: UsbAdb
    }
}

/**
 * A saved Wi-Fi host. The shared secret is not part of the request: the transport reads it from
 * the credential store only after TLS has verified [hostPin] (W2).
 */
class WifiDestination(
    hostPin: ByteArray,
    peerId: ByteArray,
    val endpoints: List<WifiContract.Endpoint>,
    val label: String,
) {
    private val pin = hostPin.copyOf()
    private val peer = peerId.copyOf()

    init {
        require(pin.size == 32) { "host pin must be 32 bytes" }
        require(peer.size == 16) { "peer ID must be 16 bytes" }
        require(endpoints.size in 1..WifiContract.MAX_ENDPOINTS) { "1-8 endpoint candidates" }
        // Re-validates every candidate against the contract's endpoint grammar.
        endpoints.forEach { WifiContract.parseEndpoint(it.toString()) }
        WifiContract.checkLabel(label)
    }

    val hostPin: ByteArray
        get() = pin.copyOf()

    val peerId: ByteArray
        get() = peer.copyOf()

    override fun equals(other: Any?): Boolean =
        other is WifiDestination &&
            pin.contentEquals(other.pin) &&
            peer.contentEquals(other.peer) &&
            endpoints == other.endpoints &&
            label == other.label

    override fun hashCode(): Int = pin.contentHashCode() * 31 + peer.contentHashCode()

    /** Never prints the pin or peer ID. */
    override fun toString() = "WifiDestination($label, ${endpoints.size} endpoints)"
}
