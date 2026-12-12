package com.rokpolar.otter.sidecar

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ActivityInfo
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.graphics.drawable.GradientDrawable
import android.hardware.usb.UsbAccessory
import android.hardware.usb.UsbManager
import android.os.Build
import android.os.Bundle
import android.util.DisplayMetrics
import android.view.Surface
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.widget.TextView
import android.widget.Toast
import androidx.annotation.StringRes
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.isVisible
import com.google.android.material.button.MaterialButton
import com.google.android.material.snackbar.Snackbar
import com.rokpolar.otter.sidecar.wifi.NetworkChanges
import com.rokpolar.otter.sidecar.input.SurfaceInput
import com.rokpolar.otter.sidecar.protocol.HostCaps
import com.rokpolar.otter.sidecar.session.ConnectionRequest
import com.rokpolar.otter.sidecar.session.SessionController
import com.rokpolar.otter.sidecar.session.StreamStats
import com.rokpolar.otter.sidecar.settings.AppSettings
import com.rokpolar.otter.sidecar.ui.InkOverlayView
import com.rokpolar.otter.sidecar.settings.TransportMode
import com.rokpolar.otter.sidecar.transport.DefaultTransportFactory
import com.rokpolar.otter.sidecar.ui.SettingsActivity
import com.rokpolar.otter.sidecar.ui.WifiActivity
import com.rokpolar.otter.sidecar.ui.lastConnectionLabel
import com.rokpolar.otter.sidecar.ui.message
import com.rokpolar.otter.sidecar.wifi.AutoConnect
import com.rokpolar.otter.sidecar.wifi.UsbWifiPairing
import com.rokpolar.otter.sidecar.wifi.WifiFailure
import com.rokpolar.otter.sidecar.wifi.WifiServices

class MainActivity : AppCompatActivity(), SurfaceHolder.Callback, SessionController.Host {
    private lateinit var surfaceView: SurfaceView
    private lateinit var homeOverlay: View
    private lateinit var statusProgress: View
    private lateinit var statusDot: View
    private lateinit var statusText: TextView
    private lateinit var configText: TextView
    private lateinit var statsText: TextView
    private lateinit var hostText: TextView
    private lateinit var settings: AppSettings
    private lateinit var surfaceInput: SurfaceInput
    private lateinit var sessions: SessionController
    private lateinit var disconnectButton: View

    /**
     * The computer the user chose in [WifiActivity] (or auto-connect picked) for this run of the
     * app. Reopened after the app returns to the foreground; cleared by Disconnect or a failure
     * that needs the user.
     */
    private var wifiChoice: ConnectionRequest.Wifi? = null

    /** A computer saved over USB in this run: unplugging the cable switches to it over Wi-Fi. */
    private var provisionedPin: ByteArray? = null
    /** Whether a USB host is connected (USB_STATE); null until the first report. */
    private var usbConnected: Boolean? = null
    private var usbPrompt: AlertDialog? = null
    private val wifiBack =
        object : OnBackPressedCallback(false) {
            override fun handleOnBackPressed() = disconnectWifi(byUser = true)
        }

    private var destroyed = false
    private var resumed = false

    private enum class UiState {
        WAITING,
        CONNECTED,
        STREAMING,
    }

    private val usbReceiver =
        object : BroadcastReceiver() {
            override fun onReceive(context: Context?, intent: Intent?) {
                // Back to the ADB listener, as before; a Wi-Fi session is not the accessory's to end.
                if (
                    intent?.action == UsbManager.ACTION_USB_ACCESSORY_DETACHED &&
                        settings.transportMode == TransportMode.USB &&
                        sessions.activeRequest !is ConnectionRequest.Wifi
                ) {
                    if (!switchToProvisionedComputer()) sessions.open(ConnectionRequest.UsbAdb)
                }
            }
        }

    /** The cable to a computer (ADB or AOA): unplug switches to a USB-provisioned computer,
     * plugging in during Wi-Fi offers to switch to USB. */
    private val usbStateReceiver =
        object : BroadcastReceiver() {
            override fun onReceive(context: Context?, intent: Intent?) {
                if (intent?.action != ACTION_USB_STATE) return
                val connected = intent.getBooleanExtra(EXTRA_USB_CONNECTED, false)
                val previous = usbConnected
                usbConnected = connected
                if (isInitialStickyBroadcast || previous == null || previous == connected) return
                if (!connected) {
                    if (settings.transportMode == TransportMode.USB) switchToProvisionedComputer()
                } else if (wifiChoice != null) {
                    offerUsbSwitch(null)
                }
            }
        }

    override val alive: Boolean
        get() = !destroyed

    override val ready: Boolean
        get() = !destroyed && resumed && surfaceView.holder.surface.isValid

    override fun runOnUi(block: () -> Unit) {
        runOnUiThread(block)
    }

    override fun usbManager(): UsbManager = getSystemService(USB_SERVICE) as UsbManager

    override fun surface(): Surface = surfaceView.holder.surface

    override fun displayMetrics(): DisplayMetrics = windowMetrics()

    override fun lockOrientation() {
        requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_LOCKED
    }

    private var congestion: Snackbar? = null

    override fun suggestLowerQuality() {
        val current = sessions.activeSession ?: return
        val choice = wifiChoice ?: return
        congestion = Snackbar.make(surfaceView, R.string.wifi_congested, 15_000)
            .setAction(R.string.wifi_lower_quality) {
                if (ready && sessions.activeSession === current && wifiChoice == choice) {
                    val lower = choice.copy(lowerQuality = true)
                    wifiChoice = lower
                    sessions.open(lower)
                }
            }.also { it.show() }
    }

    override fun showWaiting(@StringRes detail: Int?) {
        congestion?.dismiss()
        congestion = null
        // Between connections the screen turns freely; the next connection uses the new orientation.
        requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        setUiState(UiState.WAITING)
        if (detail != null) statusText.setText(detail)
    }

    override fun showConnected() {
        setUiState(UiState.CONNECTED)
    }

    override fun showConfigured(width: Int, height: Int) {
        surfaceInput.applyAspectRatio(width, height)
    }

    override fun showStreaming() {
        setUiState(UiState.STREAMING)
    }

    override fun showHostCaps(caps: HostCaps) {
        settings.lastHost = caps
        updateHostLabel()
    }

    private fun updateHostLabel() {
        val caps = settings.lastHost
        hostText.visibility = if (caps == null) View.GONE else View.VISIBLE
        if (caps != null) hostText.text = caps.lastConnectionLabel(this)
    }

    override fun showStats(stats: StreamStats) {
        statsText.text =
            getString(R.string.stream_stats, stats.width, stats.height, stats.fps, stats.mbps)
    }

    override fun reconnect() {
        startWhenReady()
    }

    override fun usbWifiPairing(): UsbWifiPairing =
        UsbWifiPairing(
            WifiServices.tabletLabel(),
            UsbWifiPairing.saver(WifiServices.store(this)),
            onProvisioned = { provision ->
                runOnUiThread {
                    if (destroyed) return@runOnUiThread
                    provisionedPin = provision.pin
                    Toast.makeText(this, getString(R.string.wifi_usb_ready, provision.label), Toast.LENGTH_LONG).show()
                }
            },
        )

    /**
     * After USB-assisted pairing, unplugging the cable connects to that computer over Wi-Fi and
     * makes Wi-Fi the connection method. Returns false when nothing was provisioned.
     */
    private fun switchToProvisionedComputer(): Boolean {
        val pin = provisionedPin ?: return false
        provisionedPin = null
        val host = WifiServices.store(this).find(pin)?.takeIf { it.committed } ?: return false
        settings.transportMode = TransportMode.WIFI
        wifiChoice = WifiServices.request(host)
        AutoConnect.shared.onManualConnect()
        updateWifiControls()
        sessions.connectionRequested = false
        startWhenReady()
        return true
    }

    /** USB appeared during a Wi-Fi session: ask, then end Wi-Fi before opening USB. */
    private fun offerUsbSwitch(accessoryIntent: Intent?) {
        if (usbPrompt?.isShowing == true || destroyed) return
        usbPrompt =
            AlertDialog.Builder(this)
                .setTitle(R.string.usb_switch_title)
                .setMessage(R.string.usb_switch_message)
                .setNegativeButton(R.string.usb_switch_keep, null)
                .setPositiveButton(R.string.usb_switch_confirm) { _, _ ->
                    disconnectWifi(byUser = false)
                    settings.transportMode = TransportMode.USB
                    if (accessoryIntent != null) intent = accessoryIntent
                    sessions.connectionRequested = false
                    startWhenReady()
                }
                .show()
    }

    private fun usbAttached(): Boolean =
        usbConnected == true || !(getSystemService(USB_SERVICE) as UsbManager).accessoryList.isNullOrEmpty()

    override fun showWifiFailure(failure: WifiFailure) {
        if (failure.terminal) {
            // Needs the user (revoked, pin changed…): auto-connect waits for a manual connect.
            AutoConnect.shared.onUserStop()
            wifiChoice = null
            updateWifiControls()
        }
        statusText.setText(failure.kind.message())
    }

    /** [byUser]: the Disconnect button or Back, which also pauses auto-connect. */
    private fun disconnectWifi(byUser: Boolean = false) {
        if (byUser) AutoConnect.shared.onUserStop()
        wifiChoice = null
        sessions.stop()
        updateWifiControls()
    }

    private fun updateWifiControls() {
        disconnectButton.isVisible = wifiChoice != null
        wifiBack.isEnabled = wifiChoice != null
        if (resumed && wifiChoice != null) networkChanges.start() else networkChanges.stop()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        settings = AppSettings(this)
        if (savedInstanceState == null) AutoConnect.shared.onLaunch()
        sessions =
            SessionController(
                settings,
                this,
                DefaultTransportFactory(
                    usbManager = { getSystemService(USB_SERVICE) as UsbManager },
                    wifi = { WifiServices.transport(this, it) },
                ),
            )
        surfaceView = findViewById(R.id.surfaceView)
        val inkOverlay = findViewById<InkOverlayView>(R.id.inkOverlay)
        homeOverlay = findViewById(R.id.homeOverlay)
        statusProgress = findViewById(R.id.statusProgress)
        statusDot = findViewById(R.id.statusDot)
        statusText = findViewById(R.id.statusText)
        configText = findViewById(R.id.configText)
        statsText = findViewById(R.id.statsText)
        hostText = findViewById(R.id.hostText)
        // Samsung's Auto Blocker (One UI 6+) blocks commands over the USB cable, so ADB never connects.
        findViewById<View>(R.id.howtoSamsung).isVisible = Build.MANUFACTURER.equals("samsung", ignoreCase = true)
        updateHostLabel()
        surfaceInput =
            SurfaceInput(this, surfaceView, inkOverlay, settings) { sessions.touchSender }
        surfaceView.holder.addCallback(this)

        findViewById<MaterialButton>(R.id.settingsButton).setOnClickListener {
            startActivity(Intent(this, SettingsActivity::class.java))
        }
        findViewById<MaterialButton>(R.id.wifiButton).setOnClickListener {
            startActivity(Intent(this, WifiActivity::class.java))
        }
        disconnectButton = findViewById(R.id.disconnectButton)
        disconnectButton.setOnClickListener { disconnectWifi(byUser = true) }
        onBackPressedDispatcher.addCallback(this, wifiBack)
        takeWifiChoice(intent)

        // This protected system broadcast is exempt from Android 14 export flags.
        registerReceiver(usbReceiver, IntentFilter(UsbManager.ACTION_USB_ACCESSORY_DETACHED))
        ContextCompat.registerReceiver(
            this,
            usbStateReceiver,
            IntentFilter(ACTION_USB_STATE),
            ContextCompat.RECEIVER_NOT_EXPORTED,
        )

        setUiState(UiState.WAITING)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (intent.action == UsbManager.ACTION_USB_ACCESSORY_ATTACHED) {
            if (wifiChoice != null) {
                setIntent(Intent(this, MainActivity::class.java))
                offerUsbSwitch(intent)
            } else {
                startWhenReady()
            }
        } else if (takeWifiChoice(intent)) {
            sessions.connectionRequested = false
            startWhenReady()
        }
    }

    private val networkChanges by lazy {
        NetworkChanges(this) { sessions.networkChanged() }
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        if (wifiChoice != null) networkChanges.start()
        updateConfigLabel()
        enterImmersive()
        startWhenReady()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        updateConfigLabel()
    }

    override fun onStop() {
        resumed = false
        networkChanges.stop()
        sessions.stop()
        super.onStop()
    }

    override fun onDestroy() {
        destroyed = true
        sessions.stop()
        sessions.shutdown()
        unregisterReceiver(usbReceiver)
        unregisterReceiver(usbStateReceiver)
        usbPrompt?.dismiss()
        super.onDestroy()
    }

    override fun surfaceCreated(holder: SurfaceHolder) {
        enterImmersive()
        startWhenReady()
    }

    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {}

    override fun surfaceDestroyed(holder: SurfaceHolder) {
        sessions.stop()
    }

    /** Reads a computer chosen in [WifiActivity]; true when there was one. */
    private fun takeWifiChoice(intent: Intent?): Boolean {
        if (intent?.action != ACTION_CONNECT_WIFI) return false
        val id = intent.getStringExtra(EXTRA_HOST)
        setIntent(Intent(this, MainActivity::class.java))
        val host = WifiServices.store(this).hosts().firstOrNull { it.id == id } ?: return false
        AutoConnect.shared.onManualConnect()
        wifiChoice = WifiServices.request(host)
        updateWifiControls()
        return true
    }

    private fun startWhenReady() {
        if (!ready) return
        if (intent?.action == UsbManager.ACTION_USB_ACCESSORY_ATTACHED) {
            val accessoryIntent = intent
            intent = Intent(this, MainActivity::class.java)
            openAccessory(accessoryIntent)
        } else if (settings.transportMode == TransportMode.WIFI) {
            if (wifiChoice == null) autoConnect()
            val choice = wifiChoice
            // A forgotten computer is no longer offered.
            if (choice != null && WifiServices.store(this).find(choice.destination.hostPin) == null) {
                disconnectWifi()
            } else if (choice != null && (!sessions.connectionRequested || sessions.activeRequest != choice)) {
                sessions.open(choice)
            } else if (choice == null && sessions.activeRequest != null) {
                sessions.stop() // Wi-Fi chosen: the USB listener closes until a computer is picked
            }
        } else if (wifiChoice != null) {
            disconnectWifi() // back to USB
            startWhenReady()
        } else if (!sessions.connectionRequested) {
            val attached = (getSystemService(USB_SERVICE) as UsbManager).accessoryList?.firstOrNull()
            sessions.open(ConnectionRequest.usb(attached))
        }
    }

    /** Opt-in: reconnect to the last computer (Tier 1 saved address + Tier 2 discovery). */
    private fun autoConnect() {
        val host =
            AutoConnect.shared.choose(
                settings.wifiAutoConnect,
                wifiMode = true,
                usbAttached = usbAttached(),
                hosts = WifiServices.store(this).hosts(),
            ) ?: return
        wifiChoice = WifiServices.request(host)
        updateWifiControls()
    }

    private fun openAccessory(intent: Intent) {
        val accessory =
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                intent.getParcelableExtra(UsbManager.EXTRA_ACCESSORY, UsbAccessory::class.java)
            } else {
                @Suppress("DEPRECATION") intent.getParcelableExtra(UsbManager.EXTRA_ACCESSORY)
            }
        sessions.open(ConnectionRequest.usb(accessory))
    }

    private fun setUiState(state: UiState) {
        statusProgress.visibility = if (state == UiState.CONNECTED) View.VISIBLE else View.GONE
        statusDot.visibility = if (state == UiState.CONNECTED) View.GONE else View.VISIBLE
        when (state) {
            UiState.WAITING -> {
                surfaceInput.onWaiting()
                homeOverlay.visibility = View.VISIBLE
                statsText.visibility = View.GONE
                val choice = wifiChoice
                statusText.text =
                    when {
                        choice != null -> getString(R.string.wifi_connecting, choice.destination.label)
                        settings.transportMode == TransportMode.WIFI -> getString(R.string.wifi_choose_computer)
                        else -> getString(R.string.waiting)
                    }
                tintDot(R.color.dot_waiting)
            }
            UiState.CONNECTED -> {
                homeOverlay.visibility = View.VISIBLE
                statusText.text = getString(R.string.connected)
                tintDot(R.color.dot_connected)
            }
            UiState.STREAMING -> {
                homeOverlay.visibility = View.GONE
                statusText.text = getString(R.string.streaming)
                statsText.visibility = if (settings.showStats) View.VISIBLE else View.GONE
                tintDot(R.color.dot_streaming)
            }
        }
        updateConfigLabel()
    }

    private fun tintDot(colorRes: Int) {
        val bg = statusDot.background.mutate()
        if (bg is GradientDrawable) {
            bg.color = ColorStateList.valueOf(ContextCompat.getColor(this, colorRes))
        }
    }

    private fun updateConfigLabel() {
        val metrics = windowMetrics()
        configText.text =
            getString(
                R.string.current_config,
                settings.resolutionLabel(metrics),
                settings.fps,
                settings.bitrateMbps,
            )
    }

    /**
     * The size of Otter's window: the whole screen when full screen, less in split screen or a
     * freeform window, so the computer makes a display the shape of what the user can see.
     */
    private fun windowMetrics(): DisplayMetrics {
        val metrics = DisplayMetrics()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val bounds = windowManager.currentWindowMetrics.bounds
            metrics.widthPixels = bounds.width()
            metrics.heightPixels = bounds.height()
            metrics.densityDpi = resources.configuration.densityDpi
        } else {
            @Suppress("DEPRECATION") windowManager.defaultDisplay.getRealMetrics(metrics)
        }
        return metrics
    }

    private fun enterImmersive() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            window.insetsController?.let {
                it.hide(WindowInsets.Type.statusBars() or WindowInsets.Type.navigationBars())
                it.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            }
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility =
                (View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or
                    View.SYSTEM_UI_FLAG_FULLSCREEN or
                    View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
                    View.SYSTEM_UI_FLAG_LAYOUT_STABLE)
        }
    }

    companion object {
        const val ACTION_CONNECT_WIFI = "com.rokpolar.otter.sidecar.CONNECT_WIFI"
        const val EXTRA_HOST = "host"
        /** Sticky system broadcast for the USB cable to a host (not in the public SDK constants). */
        private const val ACTION_USB_STATE = "android.hardware.usb.action.USB_STATE"
        private const val EXTRA_USB_CONNECTED = "connected"
    }
}
