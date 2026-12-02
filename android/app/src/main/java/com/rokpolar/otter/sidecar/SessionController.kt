package com.rokpolar.otter.sidecar

import android.hardware.usb.UsbAccessory
import android.hardware.usb.UsbManager
import android.util.DisplayMetrics
import android.view.Surface
import androidx.annotation.StringRes
import java.io.InputStream
import java.io.OutputStream
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong
import java.util.concurrent.atomic.AtomicReference

/**
 * One control queue owns transport and protocol threads. The activity only reports readiness and
 * paints the callbacks that belong to the current session.
 */
internal class SessionController(
    private val settings: AppSettings,
    private val host: Host,
) {
    interface Host {
        val alive: Boolean
        val ready: Boolean

        fun runOnUi(block: () -> Unit)

        fun usbManager(): UsbManager

        fun surface(): Surface

        fun displayMetrics(): DisplayMetrics

        /** Called on the UI thread: keep the screen in its current orientation until showWaiting. */
        fun lockOrientation()

        fun showWaiting(@StringRes detail: Int?)

        fun showConnected()

        fun showConfigured(width: Int, height: Int)

        fun showStreaming()

        fun showStats(stats: StreamStats)

        fun showHostCaps(caps: HostCaps)

        fun reconnect()
    }

    @Volatile private var streamServer: StreamServer? = null
    @Volatile private var accessoryConnection: AccessoryConnection? = null
    @Volatile private var sessionThread: Thread? = null
    @Volatile var activeSession: VideoSession? = null
        private set

    var connectionRequested = false
    val touchSender: TouchSender?
        get() = activeSession?.touchSender

    private val generation = AtomicLong(0)
    private val sessionLock = Any()
    private val sessionControl =
        Executors.newSingleThreadExecutor { Thread(it, "OtterSessionControl") }

    fun open(accessory: UsbAccessory?) {
        if (!host.ready) return
        connectionRequested = true
        val version =
            synchronized(sessionLock) { generation.incrementAndGet().also { closeTransport() } }
        val surface = host.surface()
        try {
            sessionControl.execute {
                if (!stopSessionBlocking()) {
                    host.runOnUi {
                        if (version == generation.get() && host.alive) {
                            connectionRequested = false
                            host.showWaiting(R.string.cleaning_up_previous)
                        }
                    }
                    return@execute
                }
                if (!host.alive || version != generation.get()) return@execute
                try {
                    if (accessory != null) {
                        Diagnostics.info("Otter.Transport", "Opening USB accessory (AOA)")
                        val connection = AccessoryTransport(host.usbManager()).open(accessory)
                        if (connection == null) {
                            retryTcp(version)
                            return@execute
                        }
                        accessoryConnection = connection
                        if (!host.alive || version != generation.get()) {
                            connection.close()
                            return@execute
                        }
                        startProtocolSession(
                            connection.input,
                            connection.output,
                            version,
                            surface,
                        )
                    } else {
                        val server =
                            StreamServer(
                                onClientConnected = { input, output ->
                                    startProtocolSession(input, output, version, surface)?.join()
                                },
                                onDisconnected = {},
                            )
                        streamServer = server
                        if (!host.alive || version != generation.get()) {
                            server.stop()
                            return@execute
                        }
                        server.start()
                    }
                } catch (error: Exception) {
                    Diagnostics.warn("Otter.Transport", "Could not open USB transport", error)
                    retryTcp(version)
                }
            }
        } catch (_: RejectedExecutionException) {
            // The activity may have shut down while an old connection was finishing.
        }
    }

    fun stop() {
        connectionRequested = false
        synchronized(sessionLock) {
            generation.incrementAndGet()
            closeTransport()
        }
        try {
            sessionControl.execute { stopSessionBlocking() }
        } catch (_: RejectedExecutionException) {}
        host.showWaiting(null)
    }

    fun shutdown() {
        sessionControl.shutdown()
    }

    /**
     * Measured when the host connects, not while waiting, so the orientation the user holds
     * the device in at that moment is the one sent and kept for this connection. Locking and
     * measuring run as one UI-thread step, so a turn cannot slip between them, and only while
     * [version] is still the current connection (stop() bumps it on the UI thread first).
     * Null when the connection was replaced or the UI thread did not answer in time.
     */
    private fun hello(version: Long): HelloMessage? {
        val measured = AtomicReference<DisplayMetrics?>()
        val done = CountDownLatch(1)
        host.runOnUi {
            if (host.alive && version == generation.get()) {
                host.lockOrientation()
                measured.set(host.displayMetrics())
            }
            done.countDown()
        }
        if (!done.await(UI_WAIT_SECONDS, TimeUnit.SECONDS)) return null
        val metrics = measured.get() ?: return null
        val (width, height) = settings.resolveResolution(metrics)
        return HelloMessage(
            HelloMessage.PROTOCOL_VERSION,
            width,
            height,
            metrics.densityDpi,
            settings.fps,
            settings.bitrateMbps,
        )
    }

    private fun closeTransport() =
        synchronized(sessionLock) {
            activeSession?.close()
            activeSession = null
            streamServer?.stop()
            accessoryConnection?.close()
        }

    private fun stopSessionBlocking(): Boolean {
        closeTransport()
        sessionThread?.join(3000)
        if (sessionThread?.isAlive == true || streamServer?.awaitStopped() == false) return false
        sessionThread = null
        streamServer = null
        accessoryConnection = null
        return true
    }

    private fun retryTcp(version: Long) =
        host.runOnUi {
            if (host.alive && version == generation.get()) open(null)
        }

    private fun startProtocolSession(
        input: InputStream,
        output: OutputStream,
        version: Long,
        surface: Surface,
    ): Thread? {
        // Outside sessionLock: the UI thread takes that lock in stop().
        val hello = hello(version)
        return synchronized(sessionLock) {
            if (hello == null || !host.alive || version != generation.get() || activeSession != null) {
                runCatching { input.close() }
                runCatching { output.close() }
                // A lock taken for this attempt must not outlive it.
                if (hello != null) {
                    host.runOnUi { if (host.alive && activeSession == null) host.showWaiting(null) }
                }
                return@synchronized null
            }
            val session =
                VideoSession(
                    input,
                    output,
                    surface,
                    hello,
                    onConfigured = { current, width, height ->
                        updateSessionUi(current) { host.showConfigured(width, height) }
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
                )
            activeSession = session
            updateSessionUi(session) { host.showConnected() }
            Thread(
                    {
                        try {
                            session.run()
                        } finally {
                            val reconnectUsb = accessoryConnection != null
                            synchronized(sessionLock) {
                                if (activeSession === session) activeSession = null
                            }
                            host.runOnUi {
                                if (host.alive && version == generation.get()) {
                                    host.showWaiting(null)
                                    if (reconnectUsb) {
                                        connectionRequested = false
                                        host.reconnect()
                                    }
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
        const val UI_WAIT_SECONDS = 2L
    }
}
