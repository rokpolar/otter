package com.rokpolar.otter.sidecar.transport

import android.hardware.usb.UsbAccessory
import android.hardware.usb.UsbManager
import android.os.ParcelFileDescriptor
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import java.io.Closeable
import java.io.InputStream
import java.io.OutputStream

/** Owns every duplicated USB file descriptor until the protocol worker has stopped. */
class AccessoryConnection(
    private val descriptor: ParcelFileDescriptor,
    val input: InputStream,
    val output: OutputStream,
) : Closeable {
    override fun close() {
        runCatching { input.close() }
        runCatching { output.close() }
        runCatching { descriptor.close() }
    }
}

class AccessoryTransport(
    private val manager: UsbManager,
    private val accessory: UsbAccessory,
) : ClientTransport {
    @Volatile private var connection: AccessoryConnection? = null

    override val reconnectsOnSessionEnd: Boolean = true

    override fun start(onConnected: (InputStream, OutputStream) -> Thread?): Boolean {
        Diagnostics.info(TAG, "Opening USB accessory (AOA)")
        val opened = openAccessory() ?: return false
        connection = opened
        if (onConnected(opened.input, opened.output) == null) {
            opened.close()
            connection = null
        }
        return true
    }

    override fun stop() {
        connection?.close()
        connection = null
    }

    override fun awaitStopped(): Boolean = true

    fun openAccessory(): AccessoryConnection? {
        val descriptor = manager.openAccessory(accessory) ?: return null
        var input: InputStream? = null
        var output: OutputStream? = null
        try {
            input =
                ParcelFileDescriptor.AutoCloseInputStream(
                    ParcelFileDescriptor.dup(descriptor.fileDescriptor)
                )
            output =
                ParcelFileDescriptor.AutoCloseOutputStream(
                    ParcelFileDescriptor.dup(descriptor.fileDescriptor)
                )
            return AccessoryConnection(descriptor, input, output)
        } catch (error: Exception) {
            runCatching { input?.close() }
            runCatching { output?.close() }
            descriptor.close()
            throw error
        }
    }

    companion object {
        private const val TAG = "Otter.Transport"
    }
}
