package com.rokpolar.myapp.sidecar

import android.hardware.usb.UsbAccessory
import android.hardware.usb.UsbManager
import android.os.ParcelFileDescriptor
import java.io.Closeable
import java.io.InputStream
import java.io.OutputStream

/** Own every descriptor until the protocol worker has stopped. */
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

class AccessoryTransport(private val manager: UsbManager) {
    fun open(accessory: UsbAccessory): AccessoryConnection? {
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
}
