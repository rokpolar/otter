package com.rokpolar.otter.sidecar.transport

import java.io.InputStream
import java.io.OutputStream

/**
 * Strategy contract for tablet-side USB transports (AOA direct USB pipes vs. ADB loopback TCP).
 */
interface ClientTransport {
    /**
     * True when ending one protocol session should trigger a fresh transport open (AOA USB),
     * false when the transport keeps listening across sessions on its own (TCP loopback server).
     */
    val reconnectsOnSessionEnd: Boolean

    /**
     * Non-blocking start: opens pipes or starts a background listener thread and invokes
     * [onConnected] with each established stream pair, returning false if the device couldn't open.
     */
    fun start(onConnected: (InputStream, OutputStream) -> Thread?): Boolean

    /** Closes open sockets/descriptors to unblock pending reads and writes. */
    fun stop()

    /** Waits briefly for any internal accept thread to terminate. */
    fun awaitStopped(): Boolean
}
