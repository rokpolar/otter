package com.rokpolar.otter.sidecar.session

import com.rokpolar.otter.sidecar.wifi.WifiContract
import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Assert.assertFalse
import org.junit.Test

class ConnectionPolicyTest {
    private val wifi = ConnectionRequest.Wifi(TestRequests.destination())

    @Test
    fun wifiFailureKeepsItsDestinationAndBacksOff() {
        val policy = ConnectionPolicy(jitter = 0.0)
        val delays =
            (0..5).map {
                val plan = policy.afterOpenFailure(wifi, it) as RetryPlan.Open
                assertSame(wifi, plan.request)
                plan.delayMillis
            }
        assertEquals(listOf(1_000L, 2_000L, 4_000L, 8_000L, 8_000L, 8_000L), delays)
    }

    @Test
    fun wifiNeverFallsBackToAdb() {
        val policy = ConnectionPolicy()
        for (attempt in 0..20) {
            val plan = policy.afterOpenFailure(wifi, attempt) as RetryPlan.Open
            assertTrue(plan.request is ConnectionRequest.Wifi)
        }
        val ended = policy.afterSessionEnd(wifi) as RetryPlan.Open
        assertSame(wifi, ended.request)
    }

    @Test
    fun jitterStaysWithinTwentyPercent() {
        val low = ConnectionPolicy(random = { 0.0 }).backoff(2)
        val high = ConnectionPolicy(random = { 1.0 }).backoff(2)
        assertEquals(3_200L, low)
        assertEquals(4_800L, high)
    }

    @Test
    fun usbRoutingIsUnchanged() {
        val policy = ConnectionPolicy()
        assertEquals(RetryPlan.Open(ConnectionRequest.UsbAdb, 0), policy.afterOpenFailure(ConnectionRequest.UsbAdb, 3))
        assertEquals(RetryPlan.KeepListening, policy.afterSessionEnd(ConnectionRequest.UsbAdb))
        val accessory = ConnectionRequest.UsbAccessory(TestRequests.accessory())
        assertEquals(RetryPlan.Open(ConnectionRequest.UsbAdb, 0), policy.afterOpenFailure(accessory, 0))
        assertEquals(RetryPlan.ResolveUsb, policy.afterSessionEnd(accessory))
    }

    @Test
    fun anAccessoryWhoseComputerNeverAnsweredGivesWayToAdb() {
        val accessory = ConnectionRequest.UsbAccessory(TestRequests.accessory())
        assertEquals(
            RetryPlan.Open(ConnectionRequest.UsbAdb, 0),
            ConnectionPolicy().afterSessionEnd(accessory, answered = false),
        )
    }

    @Test
    fun usbRequestForAMissingAccessoryIsAdb() {
        assertSame(ConnectionRequest.UsbAdb, ConnectionRequest.usb(null))
    }

    @Test
    fun wifiDestinationsAcceptHotspotAndEthernetEndpointsWithoutNetworkState() {
        // A tablet serving a hotspot (192.168.43.x) or an IPv6-only LAN: nothing consults
        // NetworkCapabilities.TRANSPORT_WIFI when building or routing the request.
        val destination =
            TestRequests.destination(
                listOf(WifiContract.Endpoint("192.168.43.1", 27184), WifiContract.Endpoint("fd00::2", 27184))
            )
        val plan = ConnectionPolicy().afterOpenFailure(ConnectionRequest.Wifi(destination), 0)
        assertEquals(ConnectionRequest.Wifi(destination), (plan as RetryPlan.Open).request)
    }

    @Test
    fun wifiDestinationValidatesAndHidesIdentifiers() {
        val destination = TestRequests.destination()
        assertFalse(destination.toString().contains(WifiContract.base64url(destination.peerId)))
        assertEquals(destination, TestRequests.destination())
        assertThrows(IllegalArgumentException::class.java) {
            WifiDestination(ByteArray(31), ByteArray(16), destination.endpoints, "Mac")
        }
        assertThrows(IllegalArgumentException::class.java) {
            WifiDestination(ByteArray(32), ByteArray(16), emptyList(), "Mac")
        }
        assertThrows(WifiContract.ContractException::class.java) {
            WifiDestination(ByteArray(32), ByteArray(16), listOf(WifiContract.Endpoint("mac.local", 1)), "Mac")
        }
    }
}
