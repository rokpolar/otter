package com.rokpolar.otter.sidecar.wifi

import android.content.Context
import android.os.Build
import com.rokpolar.otter.sidecar.session.ConnectionRequest
import com.rokpolar.otter.sidecar.session.WifiDestination
import com.rokpolar.otter.sidecar.transport.ClientTransport
import com.rokpolar.otter.sidecar.transport.WifiClientTransport
import java.io.File

/** App-wide Wi-Fi objects: one trust store per process, Keystore-sealed, never backed up. */
object WifiServices {
    @Volatile private var store: HostTrustStore? = null

    fun store(context: Context): HostTrustStore =
        store
            ?: synchronized(this) {
                store
                    ?: HostTrustStore(
                            AtomicTrustFile(File(context.applicationContext.noBackupFilesDir, "wifi_hosts.json")),
                            KeystoreSecretCipher(),
                        )
                        .also { store = it }
            }

    fun client(context: Context) = WifiClient(store(context), LocalNetworkRoutes(context))

    fun transport(context: Context, request: ConnectionRequest.Wifi): ClientTransport =
        WifiClientTransport(
            request.destination,
            store(context),
            newClient = { client(context) },
            locks = WifiLocks.android(context),
            discovery = { pin, feed -> HostDiscovery(context).start(pin, feed) },
        )

    fun request(host: SavedHost) =
        ConnectionRequest.Wifi(WifiDestination(host.pin, host.peerId, host.endpoints, host.label))

    /** This tablet's name on the computer: the model, trimmed to the contract's label rules. */
    fun tabletLabel(): String {
        val model = Build.MODEL?.filter { it.code >= 0x20 && it.code !in 0x7F..0x9F }.orEmpty()
        var label = ""
        for (character in model) {
            if ((label + character).toByteArray(Charsets.UTF_8).size > WifiContract.MAX_LABEL_BYTES) break
            label += character
        }
        return label.trim().ifEmpty { "Android tablet" }
    }
}
