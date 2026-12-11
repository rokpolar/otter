package com.rokpolar.otter.sidecar.session

import android.hardware.usb.UsbAccessory
import com.rokpolar.otter.sidecar.wifi.WifiContract

object TestRequests {
    fun destination(
        endpoints: List<WifiContract.Endpoint> = listOf(WifiContract.Endpoint("192.168.1.123", 27184))
    ) = WifiDestination(ByteArray(32) { 7 }, ByteArray(16) { 3 }, endpoints, "Test Mac")

    /**
     * UsbAccessory has no public constructor. Allocate one without running a constructor (what
     * Objenesis does); the tests only route it and never call its methods.
     */
    fun accessory(): UsbAccessory {
        val unsafeClass = Class.forName("sun.misc.Unsafe")
        val unsafe = unsafeClass.getDeclaredField("theUnsafe").apply { isAccessible = true }.get(null)
        return unsafeClass.getMethod("allocateInstance", Class::class.java)
            .invoke(unsafe, UsbAccessory::class.java) as UsbAccessory
    }
}
