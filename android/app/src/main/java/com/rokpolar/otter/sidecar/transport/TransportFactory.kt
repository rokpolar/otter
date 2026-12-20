package com.rokpolar.otter.sidecar.transport

import android.hardware.usb.UsbManager
import com.rokpolar.otter.sidecar.session.ConnectionRequest
import java.io.InputStream
import java.io.OutputStream

/** Creates the transport for one connection attempt. */
fun interface TransportFactory {
    fun create(request: ConnectionRequest): ClientTransport
}

/** [wifi] builds the Wi-Fi transport; without it (unit tests) Wi-Fi requests fail as unreachable. */
class DefaultTransportFactory(
    private val usbManager: () -> UsbManager,
    private val wifi: ((ConnectionRequest.Wifi) -> ClientTransport)? = null,
) : TransportFactory {
    override fun create(request: ConnectionRequest): ClientTransport =
        when (request) {
            ConnectionRequest.UsbAdb -> StreamServer()
            is ConnectionRequest.UsbAccessory -> AccessoryTransport(usbManager(), request.accessory)
            is ConnectionRequest.Wifi -> wifi?.invoke(request) ?: WifiUnavailableTransport
        }
}

/** Used when no Wi-Fi stack is wired in; the attempt fails and is retried with backoff. */
object WifiUnavailableTransport : ClientTransport {
    override fun start(onConnected: (InputStream, OutputStream) -> Thread?) = false

    override fun stop() = Unit

    override fun awaitStopped() = true
}
