package com.rokpolar.otter.sidecar.wifi

import com.rokpolar.otter.sidecar.protocol.HostCaps

/**
 * The tablet side of USB-assisted Wi-Fi pairing (docs/WIFI-PROTOCOL.md, packets 0x15–0x17) for
 * one USB session.
 *
 * The tablet offers once, only when the host's CAPS has bit 5, and accepts WIFI_PROVISION only
 * after that offer. The credential goes into the same [HostTrustStore] QR pairing uses, so the
 * host's revocation works the same way. Malformed bodies are ignored and the session goes on.
 */
class UsbWifiPairing(
    private val tabletLabel: String,
    private val save: (WifiContract.Provision) -> Unit,
    private val onProvisioned: (WifiContract.Provision) -> Unit = {},
) {
    @Volatile
    var offered = false
        private set

    /** The WIFI_OFFER body to send for [caps], or null (old host, or already offered). */
    fun offerFor(caps: HostCaps): ByteArray? {
        if (!caps.wifiPairing || offered) return null
        val body = runCatching { WifiContract.serializeWifiOffer(tabletLabel) }.getOrNull() ?: return null
        offered = true
        return body
    }

    /** Handles WIFI_PROVISION; returns the WIFI_PROVISION_RESULT body, or null to ignore it. */
    fun handleProvision(body: ByteArray): ByteArray? {
        if (!offered) return null
        val provision = WifiContract.parseWifiProvision(body) ?: return null
        val status =
            try {
                save(provision)
                STORED
            } catch (_: Exception) {
                STORAGE_UNAVAILABLE
            }
        if (status == STORED) onProvisioned(provision)
        return WifiContract.serialize(WifiContract.ProvisionResult(provision.peerId, status))
    }

    companion object {
        const val STORED = 0
        const val STORAGE_UNAVAILABLE = 2

        /** Saves into [store] as a committed record (the host commits after "stored"). */
        fun saver(store: HostTrustStore): (WifiContract.Provision) -> Unit = {
            store.saveProvisioned(it.pin, it.peerId, it.secret, it.label, it.endpoints)
        }
    }
}
