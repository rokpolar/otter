package com.rokpolar.otter.sidecar.transport

import android.hardware.usb.UsbManager
import com.rokpolar.otter.sidecar.session.ConnectionRequest
import java.io.InputStream
import java.io.OutputStream

/** Creates the transport for one connection attempt. */
fun interface TransportFactory {
    fun create(request: ConnectionRequest): ClientTransport
}

class DefaultTransportFactory(private val usbManager: () -> UsbManager) : TransportFactory {
    override fun create(request: ConnectionRequest): ClientTransport =
        when (request) {
            ConnectionRequest.UsbAdb -> StreamServer()
            is ConnectionRequest.UsbAccessory -> AccessoryTransport(usbManager(), request.accessory)
            is ConnectionRequest.Wifi -> WifiUnavailableTransport
        }
}

/**
 * Placeholder until the authenticated Wi-Fi client lands (W2). Nothing in the UI creates a Wi-Fi
 * request yet; if something does, the attempt fails and is retried with the same destination.
 */
object WifiUnavailableTransport : ClientTransport {
    override fun start(onConnected: (InputStream, OutputStream) -> Thread?) = false

    override fun stop() = Unit

    override fun awaitStopped() = true
}
