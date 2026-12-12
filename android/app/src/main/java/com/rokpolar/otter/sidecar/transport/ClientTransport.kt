package com.rokpolar.otter.sidecar.transport

import com.rokpolar.otter.sidecar.wifi.WifiFailure
import java.io.InputStream
import java.io.OutputStream

/**
 * Strategy contract for tablet-side transports (AOA USB pipes, ADB loopback TCP, and Wi-Fi). What happens after a session ends is decided per request by `ConnectionPolicy`.
 */
interface ClientTransport {
    /**
     * Non-blocking start: opens pipes or starts a background listener thread and invokes
     * [onConnected] with each established stream pair, returning false if the device couldn't open.
     */
    fun start(onConnected: (InputStream, OutputStream) -> Thread?): Boolean

    /** Closes open sockets/descriptors to unblock pending reads and writes. */
    fun stop()

    /** Waits briefly for any internal accept thread to terminate. */
    fun awaitStopped(): Boolean

    val wifiFeatures: Int
        get() = 0

    /** Why the last [start] returned false, when the transport knows (Wi-Fi auth errors). */
    val openFailure: WifiFailure?
        get() = null
}
