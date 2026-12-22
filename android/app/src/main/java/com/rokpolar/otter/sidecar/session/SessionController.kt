package com.rokpolar.otter.sidecar.session

import android.hardware.usb.UsbManager
import android.util.DisplayMetrics
import android.view.Surface
import androidx.annotation.StringRes
import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.input.TouchSender
import com.rokpolar.otter.sidecar.protocol.CameraControl
import com.rokpolar.otter.sidecar.protocol.HelloMessage
import com.rokpolar.otter.sidecar.protocol.HostCaps
import com.rokpolar.otter.sidecar.protocol.MicControl
import com.rokpolar.otter.sidecar.settings.AppSettings
import com.rokpolar.otter.sidecar.settings.ResolutionPreset
import com.rokpolar.otter.sidecar.settings.VideoProfile
import com.rokpolar.otter.sidecar.transport.ClientTransport
import com.rokpolar.otter.sidecar.transport.DefaultTransportFactory
import com.rokpolar.otter.sidecar.transport.TransportFactory
import com.rokpolar.otter.sidecar.wifi.UsbWifiPairing
import com.rokpolar.otter.sidecar.wifi.WifiFailure
import java.io.InputStream
import java.io.OutputStream
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong
import java.util.concurrent.atomic.AtomicReference

/**
 * Single-threaded control coordinator owning transport selection and protocol session lifecycle.
 * The activity reports UI readiness and renders callbacks belonging to the active session.
 *
 * Every [open] carries a typed [ConnectionRequest] and starts a new generation. Retries are routed
 * by [ConnectionPolicy] and re-check the generation before running, so a stale retry or callback
 * from an earlier request never reopens it.
 */
class SessionController(
    private val settings: AppSettings,
    private val host: Host,
    transports: TransportFactory? = null,
    private val policy: ConnectionPolicy = ConnectionPolicy(),
    private val retryTimer: ScheduledExecutorService =
        Executors.newSingleThreadScheduledExecutor { Thread(it, "OtterRetry").apply { isDaemon = true } },
) {
    private val transports = transports ?: DefaultTransportFactory(usbManager = { host.usbManager() })

    interface Host {
        val alive: Boolean
        val ready: Boolean

        fun runOnUi(block: () -> Unit)

        fun usbManager(): UsbManager

        fun surface(): Surface

        fun displayMetrics(): DisplayMetrics

        /** Called on the UI thread: keep the screen landscape or portrait, as it is now, until showWaiting. */
        fun lockOrientation()

        fun showWaiting(@StringRes detail: Int?)

        /** The computer ended a session that was running. Called just before [showWaiting]. */
        fun connectionLost() {}

        fun showConnected()

        /** The computer sends [width]×[height]; [asked] is what the tablet's HELLO asked for. */
        fun showConfigured(width: Int, height: Int, asked: Pair<Int, Int>)

        fun showStreaming()

        fun suggestLowerQuality() {}

        fun showStats(stats: StreamStats)

        fun showHostCaps(caps: HostCaps)

        /** The computer's answer to the camera stream this tablet sends. */
        fun cameraControl(control: CameraControl) {}

        /** The computer's answer to the microphone stream this tablet sends. */
        fun micControl(control: MicControl) {}

        fun reconnect()

        /** A Wi-Fi attempt failed; terminal failures are not retried. Called on the UI thread. */
        fun showWifiFailure(failure: WifiFailure) {}

        /**
         * USB-assisted Wi-Fi pairing for a new USB session, or null to never offer it. Called on
         * the session-control thread; never for Wi-Fi sessions.
         */
        fun usbWifiPairing(): UsbWifiPairing? = null
    }

    @Volatile private var activeTransport: ClientTransport? = null
    @Volatile private var sessionThread: Thread? = null

    @Volatile
    var activeSession: VideoSession? = null
        private set

    var connectionRequested = false
    val touchSender: TouchSender?
        get() = activeSession?.touchSender

    /** The request of the current generation, kept across retries; null after [stop]. */
    @Volatile
    var activeRequest: ConnectionRequest? = null
        private set

    @Volatile private var failures = 0
    @Volatile private var pendingRetry: ScheduledFuture<*>? = null

    private val generation = AtomicLong(0)
    private val sessionLock = Any()
    private val sessionControl =
        Executors.newSingleThreadExecutor { Thread(it, "OtterSessionControl") }

    fun open(request: ConnectionRequest) = open(request, retry = false)

    private fun open(request: ConnectionRequest, retry: Boolean) {
        if (!host.ready) return
        connectionRequested = true
        val version =
            synchronized(sessionLock) {
                pendingRetry?.cancel(false)
                pendingRetry = null
                if (!retry || request != activeRequest) failures = 0
                activeRequest = request
                generation.incrementAndGet().also { closeTransport() }
            }
        try {
            sessionControl.execute {
                if (!stopSessionBlocking()) {
                    host.runOnUi {
                        if (version == generation.get() && host.alive) {
                            connectionRequested = request is ConnectionRequest.Wifi
                            host.showWaiting(R.string.cleaning_up_previous)
                            if (request is ConnectionRequest.Wifi) {
                                retry(version, policy.afterSessionEnd(request))
                            }
                        }
                    }
                    return@execute
                }
                if (!host.alive || version != generation.get()) return@execute
                val transport = transports.create(request)
                activeTransport = transport
                if (!host.alive || version != generation.get()) {
                    transport.stop()
                    return@execute
                }
                try {
                    val opened =
                        transport.start { input, output ->
                            startProtocolSession(input, output, version, request)
                        }
                    if (!opened) {
                        val failure = transport.openFailure
                        if (failure != null) {
                            host.runOnUi {
                                if (host.alive && version == generation.get()) host.showWifiFailure(failure)
                            }
                        }
                        retry(version, policy.afterOpenFailure(request, failures++, failure))
                    }
                } catch (error: Exception) {
                    Diagnostics.warn(TAG, "Could not open $request transport", error)
                    retry(version, policy.afterOpenFailure(request, failures++))
                }
            }
        } catch (_: RejectedExecutionException) {
            // The activity may have shut down while an old connection was finishing.
        }
    }

    fun networkChanged() {
        val request = activeRequest as? ConnectionRequest.Wifi ?: return
        if (host.ready) open(request)
    }

    fun stop() {
        connectionRequested = false
        synchronized(sessionLock) {
            generation.incrementAndGet()
            pendingRetry?.cancel(false)
            pendingRetry = null
            activeRequest = null
            closeTransport()
        }
        try {
            sessionControl.execute { stopSessionBlocking() }
        } catch (_: RejectedExecutionException) {}
        host.showWaiting(null)
    }

    fun shutdown() {
        sessionControl.shutdown()
        retryTimer.shutdownNow()
    }

    /** Runs [plan] only while [version] is still the current generation. */
    private fun retry(version: Long, plan: RetryPlan) {
        when (plan) {
            RetryPlan.KeepListening -> Unit
            is RetryPlan.Stop ->
                synchronized(sessionLock) {
                    if (version == generation.get()) {
                        activeRequest = null
                        connectionRequested = false
                    }
                }
            RetryPlan.ResolveUsb ->
                host.runOnUi {
                    if (host.alive && version == generation.get()) {
                        connectionRequested = false
                        host.reconnect()
                    }
                }
            is RetryPlan.Open -> {
                val reopen = {
                    host.runOnUi {
                        if (host.alive && version == generation.get()) open(plan.request, retry = true)
                    }
                }
                if (plan.delayMillis <= 0) {
                    reopen()
                } else {
                    synchronized(sessionLock) {
                        if (version != generation.get()) return
                        pendingRetry =
                            try {
                                retryTimer.schedule(reopen, plan.delayMillis, TimeUnit.MILLISECONDS)
                            } catch (_: RejectedExecutionException) {
                                null
                            }
                    }
                }
            }
        }
    }

    /**
     * Measured when the host connects, not while waiting, so the orientation the user holds
     * the device in at that moment is the one sent and kept for this connection.
     */
    private fun hello(version: Long, profile: VideoProfile): Pair<HelloMessage, Surface>? {
        val measured = AtomicReference<Pair<DisplayMetrics, Surface>?>()
        val done = CountDownLatch(1)
        host.runOnUi {
            if (host.alive && version == generation.get()) {
                host.lockOrientation()
                measured.set(host.displayMetrics() to host.surface())
            }
            done.countDown()
        }
        if (!done.await(UI_WAIT_SECONDS, TimeUnit.SECONDS)) return null
        val (metrics, surface) = measured.get() ?: return null
        val (width, height) = settings.resolveResolution(metrics, profile)
        val hello =
            HelloMessage(
                HelloMessage.PROTOCOL_VERSION,
                width,
                height,
                metrics.densityDpi,
                profile.fps,
                profile.bitrateMbps,
            )
        return hello to surface
    }

    /** Wi-Fi requests use the separate Wi-Fi video profile; USB keeps the existing settings. */
    internal fun profileFor(request: ConnectionRequest): VideoProfile {
        if (request !is ConnectionRequest.Wifi) return settings.usbProfile
        val profile = settings.wifiProfile
        return if (request.lowerQuality) {
            VideoProfile(ResolutionPreset.P1280, minOf(30, profile.fps), minOf(4, profile.bitrateMbps))
        } else profile
    }

    private fun closeTransport() =
        synchronized(sessionLock) {
            activeTransport?.stop()
            activeSession?.close()
            activeSession = null
        }

    private fun stopSessionBlocking(): Boolean {
        closeTransport()
        sessionThread?.join(3000)
        if (sessionThread?.isAlive == true || activeTransport?.awaitStopped() == false) {
            return false
        }
        sessionThread = null
        activeTransport = null
        return true
    }

    private fun startProtocolSession(
        input: InputStream,
        output: OutputStream,
        version: Long,
        request: ConnectionRequest,
    ): Thread? {
        // Outside sessionLock: the UI thread takes that lock in stop().
        val prepared = hello(version, profileFor(request))
        if (prepared == null && request is ConnectionRequest.Wifi) {
            retry(version, policy.afterSessionEnd(request))
        }
        return synchronized(sessionLock) {
            if (prepared == null || !host.alive || version != generation.get() || activeSession != null) {
                runCatching { input.close() }
                runCatching { output.close() }
                if (prepared != null) {
                    host.runOnUi { if (host.alive && activeSession == null) host.showWaiting(null) }
                }
                return@synchronized null
            }
            val (hello, surface) = prepared
            failures = 0
            val session =
                VideoSession(
                    input,
                    output,
                    surface,
                    hello,
                    onConfigured = { current, width, height ->
                        updateSessionUi(current) { host.showConfigured(width, height, hello.width to hello.height) }
                    },
                    onRendered = { current ->
                        updateSessionUi(current) { host.showStreaming() }
                    },
                    onStats = { current, stats ->
                        updateSessionUi(current) { host.showStats(stats) }
                    },
                    onHostCaps = { current, caps ->
                        updateSessionUi(current) { host.showHostCaps(caps) }
                    },
                    onCameraControl = { current, control ->
                        updateSessionUi(current) { host.cameraControl(control) }
                    },
                    onMicControl = { current, control ->
                        updateSessionUi(current) { host.micControl(control) }
                    },
                    onCongested = { current ->
                        if (request is ConnectionRequest.Wifi && !request.lowerQuality) {
                            updateSessionUi(current) { host.suggestLowerQuality() }
                        }
                    },
                    wifiFeatures = activeTransport?.wifiFeatures ?: 0,
                    wifiPairing = if (request is ConnectionRequest.Wifi) null else host.usbWifiPairing(),
                )
            activeSession = session
            updateSessionUi(session) { host.showConnected() }
            Thread(
                    {
                        try {
                            session.run()
                        } finally {
                            synchronized(sessionLock) {
                                if (activeSession === session) activeSession = null
                            }
                            host.runOnUi {
                                if (host.alive && version == generation.get()) {
                                    val dead = request is ConnectionRequest.UsbAccessory && !session.answered
                                    if (!dead) host.connectionLost()
                                    host.showWaiting(null)
                                    retry(version, policy.afterSessionEnd(request, session.answered))
                                }
                            }
                        }
                    },
                    "OtterProtocol",
                )
                .also {
                    sessionThread = it
                    it.start()
                }
        }
    }

    private fun updateSessionUi(session: VideoSession, update: () -> Unit) {
        host.runOnUi { if (host.alive && activeSession === session) update() }
    }

    private companion object {
        const val TAG = "Otter.Transport"
        const val UI_WAIT_SECONDS = 2L
    }
}
