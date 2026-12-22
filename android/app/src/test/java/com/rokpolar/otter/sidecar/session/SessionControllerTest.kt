package com.rokpolar.otter.sidecar.session

import android.hardware.usb.UsbManager
import android.util.DisplayMetrics
import android.view.Surface
import com.rokpolar.otter.sidecar.protocol.HostCaps
import com.rokpolar.otter.sidecar.settings.AppSettings
import com.rokpolar.otter.sidecar.settings.MapSettingsStore
import com.rokpolar.otter.sidecar.transport.ClientTransport
import com.rokpolar.otter.sidecar.transport.TransportFactory
import com.rokpolar.otter.sidecar.wifi.WifiFailure
import java.io.InputStream
import java.io.OutputStream
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/** Lifecycle routing with fake transports: no USB, Surface, or decoder is touched. */
class SessionControllerTest {
    private val host = FakeHost()
    private val created = CopyOnWriteArrayList<ConnectionRequest>()
    private val timer = Executors.newSingleThreadScheduledExecutor()
    private var controller: SessionController? = null

    private class FakeTransport(
        private val opens: Boolean,
        private val gate: CountDownLatch? = null,
        override val openFailure: WifiFailure? = null,
    ) : ClientTransport {
        val stops = AtomicInteger()

        override fun start(onConnected: (InputStream, OutputStream) -> Thread?): Boolean {
            gate?.await(5, TimeUnit.SECONDS)
            return opens
        }

        override fun stop() {
            stops.incrementAndGet()
        }

        override fun awaitStopped() = true
    }

    private class FakeHost : SessionController.Host {
        override val alive = true
        override val ready = true
        val reconnects = AtomicInteger()
        val wifiFailures = CopyOnWriteArrayList<WifiFailure.Kind>()

        override fun showWifiFailure(failure: WifiFailure) {
            wifiFailures += failure.kind
        }

        override fun runOnUi(block: () -> Unit) = block()

        override fun usbManager(): UsbManager = error("not used")

        override fun surface(): Surface = error("not used")

        override fun displayMetrics(): DisplayMetrics = error("not used")

        override fun lockOrientation() = Unit

        override fun showWaiting(detail: Int?) = Unit

        override fun showConnected() = Unit

        override fun showConfigured(width: Int, height: Int, asked: Pair<Int, Int>) = Unit

        override fun showStreaming() = Unit

        override fun showStats(stats: StreamStats) = Unit

        override fun showHostCaps(caps: HostCaps) = Unit

        override fun reconnect() {
            reconnects.incrementAndGet()
        }
    }

    /** Lets a test hold an AOA open attempt until it releases the gate. */
    private var accessoryGate: CountDownLatch? = null

    /** What the next Wi-Fi attempts report when they fail to open (null: unknown). */
    private val wifiFailures = java.util.concurrent.ConcurrentLinkedQueue<WifiFailure>()

    /** Wi-Fi and AOA attempts fail to open; the ADB listener opens and just waits. */
    private fun controller(vararg backoff: Long): SessionController {
        val factory = TransportFactory { request ->
            created += request
            val gate = if (request is ConnectionRequest.UsbAccessory) accessoryGate else null
            val failure = if (request is ConnectionRequest.Wifi) wifiFailures.poll() else null
            FakeTransport(opens = request == ConnectionRequest.UsbAdb, gate = gate, openFailure = failure)
        }
        return SessionController(
                AppSettings(MapSettingsStore()),
                host,
                factory,
                ConnectionPolicy(backoff, jitter = 0.0),
                timer,
            )
            .also { controller = it }
    }

    private fun waitFor(timeoutMillis: Long = 3_000, condition: () -> Boolean) {
        val deadline = System.currentTimeMillis() + timeoutMillis
        while (!condition()) {
            check(System.currentTimeMillis() < deadline) { "timed out; created=$created" }
            Thread.sleep(5)
        }
    }

    @After
    fun tearDown() {
        controller?.stop()
        controller?.shutdown()
        timer.shutdownNow()
    }

    @Test
    fun lowerQualityIsExplicitAndSurvivesOnlyTheSelectedRequest() {
        val wifi = ConnectionRequest.Wifi(TestRequests.destination())
        val sessions = controller(60_000)
        val lower = wifi.copy(lowerQuality = true)
        assertEquals(4, sessions.profileFor(lower).bitrateMbps)
        assertEquals(1280 to 800, sessions.profileFor(lower).resolution.landscapeSize)
        assertEquals(8, sessions.profileFor(wifi).bitrateMbps)
    }

    @Test
    fun networkChangeCancelsBackoffAndStopSuppressesRecovery() {
        val wifi = ConnectionRequest.Wifi(TestRequests.destination())
        val sessions = controller(60_000)
        sessions.open(wifi)
        waitFor { created.size == 1 }
        sessions.networkChanged()
        waitFor { created.size == 2 }
        sessions.stop()
        sessions.networkChanged()
        assertNull(sessions.activeRequest)
        assertEquals(listOf(wifi, wifi), created.toList())
    }

    @Test
    fun wifiFailuresRetryTheSameDestinationAndNeverAdb() {
        val wifi = ConnectionRequest.Wifi(TestRequests.destination())
        val sessions = controller(5, 10)
        sessions.open(wifi)
        waitFor { created.size >= 4 }
        assertTrue(created.all { it == wifi })
        assertEquals(wifi, sessions.activeRequest)
    }

    @Test
    fun terminalWifiFailureStopsRetryingAndTellsTheUser() {
        val wifi = ConnectionRequest.Wifi(TestRequests.destination())
        wifiFailures += WifiFailure(WifiFailure.Kind.BUSY, retryAfterMs = 20)
        wifiFailures += WifiFailure(WifiFailure.Kind.REVOKED)
        val sessions = controller(5)
        sessions.open(wifi)
        waitFor { host.wifiFailures.size == 2 }
        Thread.sleep(100)
        assertEquals(listOf(WifiFailure.Kind.BUSY, WifiFailure.Kind.REVOKED), host.wifiFailures.toList())
        assertEquals(2, created.size) // busy was retried; revoked was not
        assertNull(sessions.activeRequest)
        assertTrue(!sessions.connectionRequested)
    }

    @Test
    fun accessoryFailureFallsBackToTheAdbListener() {
        val sessions = controller(5)
        sessions.open(ConnectionRequest.UsbAccessory(TestRequests.accessory()))
        waitFor { created.size >= 2 }
        Thread.sleep(50)
        assertEquals(2, created.size) // the ADB listener opened, so no more retries
        assertTrue(created[0] is ConnectionRequest.UsbAccessory)
        assertSame(ConnectionRequest.UsbAdb, created[1])
        assertSame(ConnectionRequest.UsbAdb, sessions.activeRequest)
    }

    @Test
    fun staleWifiRetryIsIgnoredAfterANewRequest() {
        val wifi = ConnectionRequest.Wifi(TestRequests.destination())
        val sessions = controller(150)
        sessions.open(wifi)
        waitFor { created.size == 1 }
        sessions.open(ConnectionRequest.UsbAdb) // new generation before the retry fires
        waitFor { created.size == 2 }
        Thread.sleep(400)
        assertEquals(listOf(wifi, ConnectionRequest.UsbAdb), created.toList())
        assertSame(ConnectionRequest.UsbAdb, sessions.activeRequest)
    }

    @Test
    fun staleAccessoryFallbackIsIgnoredAfterANewRequest() {
        // The AOA attempt fails only after the user already chose Wi-Fi; its immediate ADB
        // fallback belongs to the old generation and must not replace the Wi-Fi request.
        accessoryGate = CountDownLatch(1)
        val wifi = ConnectionRequest.Wifi(TestRequests.destination())
        val sessions = controller(10_000)
        sessions.open(ConnectionRequest.UsbAccessory(TestRequests.accessory()))
        waitFor { created.size == 1 }
        sessions.open(wifi)
        accessoryGate!!.countDown()
        waitFor { created.size == 2 }
        Thread.sleep(200)
        assertEquals(2, created.size)
        assertEquals(wifi, created[1])
        assertEquals(wifi, sessions.activeRequest)
    }

    @Test
    fun stopCancelsAPendingWifiRetry() {
        val sessions = controller(100)
        sessions.open(ConnectionRequest.Wifi(TestRequests.destination()))
        waitFor { created.size == 1 }
        sessions.stop()
        Thread.sleep(300)
        assertEquals(1, created.size)
        assertNull(sessions.activeRequest)
        assertEquals(0, host.reconnects.get())
    }

    @Test
    fun reopeningTheSameWifiRequestAfterStopStartsAFreshBackoff() {
        val wifi = ConnectionRequest.Wifi(TestRequests.destination())
        val sessions = controller(5, 5, 5, 10_000)
        sessions.open(wifi)
        waitFor { created.size >= 4 } // now at the 10 s step
        sessions.stop()
        val before = created.size
        sessions.open(wifi) // an explicit user retry is not a continuation of the old attempts
        waitFor { created.size >= before + 2 }
    }
}
