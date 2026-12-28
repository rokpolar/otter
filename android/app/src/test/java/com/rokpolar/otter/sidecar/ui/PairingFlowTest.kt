package com.rokpolar.otter.sidecar.ui

import android.content.ContextWrapper
import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.wifi.FakeCipher
import com.rokpolar.otter.sidecar.wifi.HostDiscovery
import com.rokpolar.otter.sidecar.wifi.HostTrustStore
import com.rokpolar.otter.sidecar.wifi.MemoryTrustFile
import com.rokpolar.otter.sidecar.wifi.SavedHost
import com.rokpolar.otter.sidecar.wifi.WifiClient
import com.rokpolar.otter.sidecar.wifi.WifiClientTest.Companion.bytes
import com.rokpolar.otter.sidecar.wifi.WifiClientTest.Companion.hostError
import com.rokpolar.otter.sidecar.wifi.WifiClientTest.ScriptedHost
import com.rokpolar.otter.sidecar.wifi.WifiContract
import com.rokpolar.otter.sidecar.wifi.WifiFailure
import com.rokpolar.otter.sidecar.wifi.WifiPinningTest.TestIdentity
import java.io.IOException
import java.security.KeyStoreException
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class PairingFlowTest {
    private val host = ScriptedHost(TestIdentity())
    private val cipher = FakeCipher()
    private val store = HostTrustStore(MemoryTrustFile(), cipher)
    private val posted = LinkedBlockingQueue<Runnable>()
    private var paired: SavedHost? = null
    private val ui =
        object : PairingFlow.Ui {
            override fun pairingChanged() {}

            override fun chooseComputer(code: String, computers: List<HostDiscovery.Computer>) = error("not expected")

            override fun askAddress(code: String) = error("not expected")

            override fun paired(host: SavedHost) {
                paired = host
            }
        }
    private val flow = PairingFlow(ContextWrapper(null), ui, { WifiClient(store) }, posted::put)

    @After fun tearDown() = host.close()

    /** Pairs with [host] from its QR code, and runs what the flow posts when that ends. */
    private fun pair() {
        val expires = System.currentTimeMillis() / 1000 + 120
        val invitation = WifiContract.Invitation(bytes(16), bytes(32), host.pin, host.endpoints, expires, "Studio Mac")
        flow.submitInvitation(WifiContract.encodeInvitation(invitation))
        assertEquals(PairingFlow.Stage.ASKING, flow.stage)
        posted.poll(20, TimeUnit.SECONDS)!!.run()
    }

    /** Nothing retries after this, so the message must ask for a new code instead of promising it. */
    @Test
    fun keystoreFailureThatLastsAsksForANewCode() {
        cipher.failure = KeyStoreException("busy")
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("pair_pending"))
        }
        host.script { peer ->
            peer.receive()
            peer.send(hostError("expired_invitation"))
        }
        repeat(5) { host.script { peer -> assertThrows(IOException::class.java) { peer.receive() } } }
        pair()
        assertEquals(PairingFlow.Stage.IDLE, flow.stage)
        assertEquals(R.string.wifi_error_keystore_pairing, flow.problem)
        assertNull(paired)
        assertFalse(store.find(host.pin)!!.committed)

        // A new code replaces the pending record.
        cipher.failure = null
        host.script { peer ->
            peer.receive()
            peer.send(WifiContract.message("pair_pending"))
            peer.send(WifiContract.message("pair_accepted"))
        }
        pair()
        assertEquals(PairingFlow.Stage.IDLE, flow.stage)
        assertNull(flow.problem)
        assertTrue(paired!!.committed)
        assertEquals(1, store.hosts().size)
        assertTrue(host.failures.toString(), host.failures.isEmpty())
    }

    @Test
    fun otherFailuresKeepTheirMessage() {
        for (kind in WifiFailure.Kind.entries - WifiFailure.Kind.KEYSTORE_UNAVAILABLE) {
            assertEquals(kind.message(), kind.pairingMessage())
        }
    }
}
