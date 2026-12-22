package com.rokpolar.otter.sidecar

import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.hardware.usb.UsbAccessory
import android.hardware.usb.UsbManager
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.provider.Settings
import android.util.DisplayMetrics
import android.view.Gravity
import android.view.Surface
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.view.inputmethod.InputMethodManager
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.annotation.StringRes
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.isVisible
import androidx.core.view.updateLayoutParams
import androidx.core.view.updatePadding
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import com.google.android.material.button.MaterialButton
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.materialswitch.MaterialSwitch
import com.google.android.material.snackbar.Snackbar
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import com.rokpolar.otter.sidecar.input.SurfaceInput
import com.rokpolar.otter.sidecar.protocol.CameraControl
import com.rokpolar.otter.sidecar.protocol.HostCaps
import com.rokpolar.otter.sidecar.protocol.MicControl
import com.rokpolar.otter.sidecar.session.ConnectionRequest
import com.rokpolar.otter.sidecar.session.SessionController
import com.rokpolar.otter.sidecar.session.StreamStats
import com.rokpolar.otter.sidecar.settings.AppSettings
import com.rokpolar.otter.sidecar.settings.TouchMode
import com.rokpolar.otter.sidecar.transport.DefaultTransportFactory
import com.rokpolar.otter.sidecar.ui.CameraPanel
import com.rokpolar.otter.sidecar.ui.ChoiceView
import com.rokpolar.otter.sidecar.ui.InUseIndicators
import com.rokpolar.otter.sidecar.ui.InkOverlayView
import com.rokpolar.otter.sidecar.ui.MicPanel
import com.rokpolar.otter.sidecar.ui.PairingFlow
import com.rokpolar.otter.sidecar.ui.PinView
import com.rokpolar.otter.sidecar.ui.RotationLock
import com.rokpolar.otter.sidecar.ui.SettingsActivity
import com.rokpolar.otter.sidecar.ui.Step
import com.rokpolar.otter.sidecar.ui.TabletState
import com.rokpolar.otter.sidecar.ui.TabletState.Link
import com.rokpolar.otter.sidecar.ui.askAddress
import com.rokpolar.otter.sidecar.ui.computerName
import com.rokpolar.otter.sidecar.ui.DeskView
import com.rokpolar.otter.sidecar.ui.keepWords
import com.rokpolar.otter.sidecar.ui.message
import com.rokpolar.otter.sidecar.ui.nearestPriority
import com.rokpolar.otter.sidecar.ui.showsStats
import com.rokpolar.otter.sidecar.wifi.AutoConnect
import com.rokpolar.otter.sidecar.wifi.HostDiscovery
import com.rokpolar.otter.sidecar.wifi.ManualAddress
import com.rokpolar.otter.sidecar.wifi.NetworkChanges
import com.rokpolar.otter.sidecar.wifi.SavedHost
import com.rokpolar.otter.sidecar.wifi.UsbWifiPairing
import com.rokpolar.otter.sidecar.wifi.WifiFailure
import com.rokpolar.otter.sidecar.wifi.WifiServices

/**
 * The computer's screen, and before it one sentence that says what is happening. The tablet always
 * answers a cable; a computer the user picks is reached over Wi-Fi instead.
 */
class MainActivity : AppCompatActivity(), SurfaceHolder.Callback, SessionController.Host,
    PairingFlow.Ui {
    private lateinit var surfaceView: SurfaceView
    private lateinit var home: View
    private lateinit var title: TextView
    private lateinit var hint: TextView
    private lateinit var desk: DeskView
    private lateinit var foot: LinearLayout
    private lateinit var pin: PinView
    private lateinit var savedList: LinearLayout
    private lateinit var statsText: TextView
    private lateinit var strip: View
    private lateinit var settings: AppSettings
    private lateinit var surfaceInput: SurfaceInput
    private lateinit var sessions: SessionController
    private lateinit var pairing: PairingFlow
    private lateinit var indicators: InUseIndicators
    private lateinit var camera: CameraPanel
    private lateinit var mic: MicPanel
    private val rotationLock by lazy { RotationLock(this) }

    private val kept by lazy { ViewModelProvider(this)[Kept::class.java] }
    private var link = Link.IDLE
    private var stopped: Boolean
        get() = kept.stopped
        set(value) { kept.stopped = value }
    private var lost = false
    private var cableStuck = false
    @StringRes private var problem: Int? = null
    private var saved: List<SavedHost> = emptyList()
    /** The user asked for the six boxes although computers are saved. */
    private var addingComputer = false

    /**
     * The computer the user picked (or auto-connect did) for this run of the app. Reopened after
     * the app returns to the foreground; cleared by Disconnect or a failure that needs the user.
     */
    private var wifiChoice: ConnectionRequest.Wifi?
        get() = kept.wifiChoice
        set(value) { kept.wifiChoice = value }

    /** What Disconnect ended, for Connect again; null for the cable. */
    private var lastWifiChoice: ConnectionRequest.Wifi?
        get() = kept.lastWifiChoice
        set(value) { kept.lastWifiChoice = value }

    /** A computer saved over USB in this run: unplugging the cable switches to it over Wi-Fi. */
    private var provisionedPin: ByteArray?
        get() = kept.provisionedPin
        set(value) { kept.provisionedPin = value }
    /** Whether a USB host is connected (USB_STATE); null until the first report. */
    private var usbConnected: Boolean? = null
    private var cableGoneAt = 0L
    /** The user disconnected the cable's computer; it waits for a new cable or Connect again. */
    private var cableHeld: Boolean
        get() = kept.cableHeld
        set(value) { kept.cableHeld = value }
    private var usbPrompt: AlertDialog? = null
    private val back =
        object : OnBackPressedCallback(false) {
            override fun handleOnBackPressed() = goBack()
        }
    private val cableTimeout = Runnable {
        cableStuck = true
        render()
    }

    private val scanQr =
        registerForActivityResult(ScanContract()) { result ->
            result.contents?.let(pairing::submitInvitation)
        }
    private val cameraPermission =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) camera.whenReleased(::launchScanner) else pairing.show(R.string.camera_denied)
        }

    private var destroyed = false
    private var resumed = false

    private val usbReceiver =
        object : BroadcastReceiver() {
            override fun onReceive(context: Context?, intent: Intent?) {
                // Back to the ADB listener, as before; a Wi-Fi session is not the accessory's to end.
                if (
                    intent?.action == UsbManager.ACTION_USB_ACCESSORY_DETACHED &&
                        !stopped &&
                        !cableHeld &&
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
                if (isInitialStickyBroadcast || previous == null || previous == connected) {
                    render()
                    return
                }
                cableStuck = false
                if (!connected) {
                    cableGoneAt = SystemClock.elapsedRealtime()
                    if (wifiChoice == null && !stopped) switchToProvisionedComputer()
                } else {
                    cableArrived(null)
                }
                render()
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

    override fun lockOrientation() = rotationLock.lock()

    private var congestion: Snackbar? = null

    override fun suggestLowerQuality() {
        val current = sessions.activeSession ?: return
        val choice = wifiChoice ?: return
        congestion = Snackbar.make(surfaceView, R.string.wifi_slow, 15_000)
            .setAction(R.string.wifi_lower_quality) {
                if (ready && sessions.activeSession === current && wifiChoice == choice) {
                    wifiChoice = choice.copy(lowerQuality = true)
                    reopen()
                }
            }.also { it.show() }
    }

    /** The camera and the microphone, at once. */
    private fun stopCapture() {
        camera.stop()
        mic.stop()
    }

    override fun showWaiting(@StringRes detail: Int?) {
        stopCapture()
        congestion?.dismiss()
        congestion = null
        // Between connections the screen turns freely; the next connection uses the new orientation.
        rotationLock.unlock()
        link = Link.IDLE
        problem = detail
        surfaceInput.onWaiting()
        render()
    }

    override fun connectionLost() {
        lost = true
    }

    override fun showConnected() {
        // Off for every new connection, until this computer offers it and the user turns it on.
        stopCapture()
        link = Link.CONNECTED
        problem = null
        pairing.cancel()
        render()
    }

    override fun showConfigured(width: Int, height: Int, asked: Pair<Int, Int>) {
        surfaceInput.applyAspectRatio(width, height)
        // Over a cable the smaller picture is the usual one; only Wi-Fi needs the explanation.
        val reduced = wifiChoice != null && AppSettings.reducedByComputer(asked, width to height)
        val note = findViewById<TextView>(R.id.resolutionNote)
        note.isVisible = reduced
        if (reduced) {
            setText(note, getString(R.string.resolution_reduced, asked.first, asked.second, width, height))
        }
    }

    override fun showStreaming() {
        link = Link.STREAMING
        lost = false
        cableStuck = false
        addingComputer = false
        getSystemService(InputMethodManager::class.java).hideSoftInputFromWindow(pin.windowToken, 0)
        render()
    }

    override fun showHostCaps(caps: HostCaps) {
        settings.lastHost = caps
        camera.offer(caps.camera)
        mic.offer(caps.mic)
    }

    override fun cameraControl(control: CameraControl) = camera.onControl(control)

    override fun micControl(control: MicControl) = mic.onControl(control)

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
                    readSaved()
                    val text = getString(R.string.wifi_usb_ready, provision.label)
                    Toast.makeText(this, text, Toast.LENGTH_LONG).show()
                }
            },
        )

    /**
     * After USB-assisted pairing, unplugging the cable connects to that computer over Wi-Fi.
     * Returns false when nothing was provisioned.
     */
    private fun switchToProvisionedComputer(): Boolean {
        val pin = provisionedPin ?: return false
        provisionedPin = null
        val host = WifiServices.store(this).find(pin)?.takeIf { it.committed } ?: return false
        connect(host)
        return true
    }

    /** A new cable connects even after Disconnect, and asks first when Wi-Fi is in use. */
    private fun cableArrived(accessoryIntent: Intent?) {
        fun switch() {
            leaveWifi()
            stopped = false
            cableHeld = false
            if (accessoryIntent != null) intent = accessoryIntent
            sessions.connectionRequested = false
            startWhenReady()
        }
        if (wifiChoice == null) {
            // A Mac makes the tablet drop off and come back to talk to it; that isn't a new cable.
            val plugged = SystemClock.elapsedRealtime() - cableGoneAt > REPLUG_MILLIS
            if (if (stopped || cableHeld) plugged else accessoryIntent != null) switch()
            return
        }
        if (usbPrompt?.isShowing == true || destroyed) return
        usbPrompt =
            MaterialAlertDialogBuilder(this)
                .setTitle(R.string.usb_switch_title)
                .setMessage(R.string.usb_switch_message)
                .setNegativeButton(R.string.usb_switch_keep, null)
                .setPositiveButton(R.string.usb_switch_confirm) { _, _ -> switch() }
                .show()
    }

    private fun usbAttached(): Boolean =
        usbConnected == true || !(getSystemService(USB_SERVICE) as UsbManager).accessoryList.isNullOrEmpty()

    override fun showWifiFailure(failure: WifiFailure) {
        link = Link.IDLE
        if (failure.terminal) {
            // Needs the user (revoked, pin changed…): auto-connect waits for a manual connect.
            AutoConnect.shared.onUserStop()
            leaveWifi()
            startWhenReady()
        }
        problem = failure.kind.message()
        render()
    }

    /** Forgets the picked computer and closes its connection. */
    private fun leaveWifi() {
        stopCapture()
        wifiChoice = null
        lost = false
        networkChanges.stop()
        sessions.stop()
    }

    private fun connect(host: SavedHost) {
        AutoConnect.shared.onManualConnect()
        stopped = false
        lost = false
        problem = null
        pairing.cancel()
        addingComputer = false
        wifiChoice = WifiServices.request(host)
        if (resumed) networkChanges.start()
        sessions.connectionRequested = false
        startWhenReady()
        render()
    }

    /** Stays disconnected, cable or not, until the user connects again. */
    private fun disconnect() {
        lastWifiChoice = wifiChoice
        stopped = true
        cableHeld = wifiChoice == null
        AutoConnect.shared.onUserStop()
        leaveWifi()
    }

    private fun connectAgain() {
        stopped = false
        cableHeld = false
        wifiChoice = lastWifiChoice
        if (wifiChoice != null) {
            AutoConnect.shared.onManualConnect()
            networkChanges.start()
        }
        sessions.connectionRequested = false
        startWhenReady()
        render()
    }

    /** Cancel or Stop looking: back to waiting for any computer. */
    private fun stopLooking() {
        when {
            pairing.stage != PairingFlow.Stage.IDLE -> pairing.cancel()
            // The computer would connect again over the cable at once.
            link == Link.CONNECTED && wifiChoice == null -> disconnect()
            else -> {
                AutoConnect.shared.onUserStop()
                leaveWifi()
                startWhenReady()
                render()
            }
        }
    }

    private fun waitForNewComputer() {
        stopped = false
        addingComputer = true
        startWhenReady()
        render()
    }

    private fun goBack() {
        when {
            strip.isVisible -> showStrip(false)
            link == Link.STREAMING -> showStrip(true)
            addingComputer && state().step == Step.WAITING -> {
                addingComputer = false
                render()
            }
            else -> stopLooking()
        }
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
        pairing = PairingFlow(this, this)
        indicators = InUseIndicators(this)
        camera = CameraPanel(this, indicators) { sessions.touchSender?.uplink }
        mic = MicPanel(this, indicators) { sessions.touchSender?.uplink }
        surfaceView = findViewById(R.id.surfaceView)
        home = findViewById(R.id.home)
        title = findViewById(R.id.title)
        hint = findViewById(R.id.hint)
        desk = findViewById(R.id.desk)
        foot = findViewById(R.id.foot)
        pin = findViewById(R.id.pin)
        savedList = findViewById(R.id.savedComputers)
        statsText = findViewById(R.id.statsText)
        strip = findViewById(R.id.stripScreen)
        surfaceInput =
            SurfaceInput(this, surfaceView, findViewById(R.id.inkOverlay), settings) { sessions.touchSender }
        surfaceView.holder.addCallback(this)
        pin.onComplete = { pairing.submit(it) }
        pin.onPaste = { text ->
            val code = ManualAddress.pairingCode(text)
            if (code != null) pin.setText(code) else pairing.submitInvitation(text)
        }
        onClick(R.id.settingsButton) { startActivity(Intent(this, SettingsActivity::class.java)) }
        onClick(R.id.scanButton, ::scanQrCode)
        onClick(R.id.newComputerButton, ::waitForNewComputer)
        onClick(R.id.helpButton, ::showUsbHelp)
        onClick(R.id.cancelButton, ::stopLooking)
        onClick(R.id.reconnectButton, ::connectAgain)
        onClick(R.id.disconnectButton, ::disconnect)
        onClick(R.id.closeStripButton) { showStrip(false) }
        strip.setOnClickListener { showStrip(false) }
        // The keyboard covers the boxes otherwise.
        val bottom = home.paddingBottom
        ViewCompat.setOnApplyWindowInsetsListener(home) { view, insets ->
            view.updatePadding(bottom = bottom + insets.getInsets(WindowInsetsCompat.Type.ime()).bottom)
            insets
        }
        onBackPressedDispatcher.addCallback(this, back)
        fitWidth()
        takeWifiChoice(intent)

        // This protected system broadcast is exempt from Android 14 export flags.
        registerReceiver(usbReceiver, IntentFilter(UsbManager.ACTION_USB_ACCESSORY_DETACHED))
        ContextCompat.registerReceiver(
            this,
            usbStateReceiver,
            IntentFilter(ACTION_USB_STATE),
            ContextCompat.RECEIVER_NOT_EXPORTED,
        )

        render()
    }

    private fun onClick(id: Int, action: () -> Unit) = findViewById<View>(id).setOnClickListener { action() }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (intent.action == UsbManager.ACTION_USB_ACCESSORY_ATTACHED) {
            setIntent(Intent(this, MainActivity::class.java))
            cableArrived(intent)
        } else {
            takeWifiChoice(intent)
        }
    }

    private val networkChanges by lazy {
        NetworkChanges(this) { sessions.networkChanged() }
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        if (wifiChoice != null) networkChanges.start()
        readSaved()
        enterImmersive()
        startWhenReady()
        render()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        fitWidth()
    }

    /** onStop can come seconds later, once the next app has drawn. */
    override fun onUserLeaveHint() {
        super.onUserLeaveHint()
        // Not for the system's own question over Otter: allowing one must not turn the other off.
        if (camera.systemAsks || mic.systemAsks) return
        camera.turnOff()
        mic.turnOff()
    }

    override fun onStop() {
        resumed = false
        // Before anything else, here and in surfaceDestroyed: never captures out of sight.
        stopCapture()
        networkChanges.stop()
        pairing.browse(false)
        showStrip(false)
        sessions.stop()
        super.onStop()
    }

    override fun onDestroy() {
        destroyed = true
        mic.stop()
        camera.release()
        pairing.cancel()
        window.decorView.removeCallbacks(cableTimeout)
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
        stopCapture()
        sessions.stop()
    }

    /** Connects to a computer picked in [SettingsActivity]. */
    private fun takeWifiChoice(intent: Intent?) {
        if (intent?.action != ACTION_CONNECT_WIFI) return
        val id = intent.getStringExtra(EXTRA_HOST)
        setIntent(Intent(this, MainActivity::class.java))
        WifiServices.store(this).hosts().firstOrNull { it.id == id }?.let(::connect)
    }

    private fun startWhenReady() {
        if (!ready) return
        if (intent?.action == UsbManager.ACTION_USB_ACCESSORY_ATTACHED) {
            val accessoryIntent = intent
            intent = Intent(this, MainActivity::class.java)
            openAccessory(accessoryIntent)
            return
        }
        if (stopped) return
        // A removed computer is no longer connected to.
        wifiChoice?.let { if (WifiServices.store(this).find(it.destination.hostPin) == null) leaveWifi() }
        if (wifiChoice == null) autoConnect()
        val choice = wifiChoice
        if (choice != null) {
            if (!sessions.connectionRequested || sessions.activeRequest != choice) sessions.open(choice)
        } else if (!sessions.connectionRequested && !cableHeld) {
            val attached = (getSystemService(USB_SERVICE) as UsbManager).accessoryList?.firstOrNull()
            sessions.open(ConnectionRequest.usb(attached))
        }
    }

    /** Opt-in: reconnect to the last computer (Tier 1 saved address + Tier 2 discovery). */
    private fun autoConnect() {
        val host =
            AutoConnect.shared.choose(
                settings.wifiAutoConnect,
                usbAttached = usbAttached(),
                hosts = WifiServices.store(this).hosts(),
            ) ?: return
        wifiChoice = WifiServices.request(host)
        networkChanges.start()
        render()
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

    // ---- What the screen shows ----

    private fun state() =
        TabletState(
            link = link,
            pairing = pairing.stage,
            stopped = stopped,
            lost = lost,
            wifi = wifiChoice != null,
            cable = usbConnected == true,
            cableStuck = cableStuck,
            debugging = Settings.Global.getInt(contentResolver, Settings.Global.ADB_ENABLED, 0) == 1,
            // Samsung's Auto Blocker (One UI 6+) blocks commands over the USB cable.
            samsung = Build.MANUFACTURER.equals("samsung", ignoreCase = true),
            offersSaved = saved.isNotEmpty() && !addingComputer,
            found = pairing.found,
            problem = problem ?: pairing.problem,
        )

    private fun render() {
        if (destroyed) return
        val state = state()
        val step = state.step
        home.isVisible = step != Step.LIVE
        if (step != Step.LIVE) showStrip(false)
        placeStats()
        setText(title, getString(state.title, computerName()))
        setText(hint, state.hint?.let(::getString).orEmpty())
        hint.isVisible = state.hint != null
        desk.show(state.desk)

        val waiting = step == Step.WAITING
        val typing = waiting && !state.offersSaved
        show(R.id.pinGroup, typing)
        if (!typing) pin.text?.clear()
        savedList.isVisible = waiting && state.offersSaved
        if (savedList.isVisible) listSaved()
        show(R.id.scanButton, typing && packageManager.hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY))
        show(R.id.newComputerButton, savedList.isVisible || step == Step.STOPPED)
        show(R.id.reconnectButton, step == Step.STOPPED)
        show(R.id.helpButton, waiting && cableStuck)
        show(R.id.settingsButton, waiting || step == Step.LOST || step == Step.STOPPED)
        val cancels = step in setOf(Step.SEARCHING, Step.ASKING, Step.CONNECTING, Step.LOST)
        show(R.id.cancelButton, cancels)
        findViewById<TextView>(R.id.cancelButton)
            .setText(if (step == Step.LOST) R.string.stop_looking else R.string.cancel)

        back.isEnabled = cancels || step == Step.LIVE || (waiting && addingComputer && saved.isNotEmpty())
        pairing.browse(resumed && (typing || pairing.stage != PairingFlow.Stage.IDLE))
        val stuckSoon = waiting && usbConnected == true && !cableHeld && !cableStuck
        window.decorView.removeCallbacks(cableTimeout)
        if (stuckSoon) window.decorView.postDelayed(cableTimeout, CABLE_TIMEOUT_MILLIS)
    }

    private fun show(id: Int, visible: Boolean) {
        findViewById<View>(id).isVisible = visible
    }

    /** Setting the same text again would make a screen reader repeat it. */
    private fun setText(view: TextView, text: String) {
        if (view.contentDescription?.toString() == text) return
        view.text = keepWords(text)
        view.contentDescription = text
    }

    /** Its name over Wi-Fi; over a cable the tablet only knows what kind of computer it is. */
    private fun computerName(): String =
        wifiChoice?.destination?.label
            ?: settings.lastHost?.computerName(this)
            ?: getString(R.string.host_unknown)

    private fun readSaved() {
        saved = WifiServices.store(this).hosts().filter { it.committed }
    }

    private fun listSaved() {
        val ids = saved.map { it.id }
        if (savedList.tag == ids) return
        savedList.tag = ids
        savedList.removeAllViews()
        for (host in saved.sortedByDescending { it.lastConnectedMillis ?: 0 }) {
            val row = layoutInflater.inflate(R.layout.row_saved_computer, savedList, false)
            row.findViewById<TextView>(R.id.name).text = host.label
            row.findViewById<MaterialButton>(R.id.connect).apply {
                contentDescription = getString(R.string.connect_to, host.label)
                setOnClickListener { connect(host) }
            }
            savedList.addView(row)
        }
    }

    /** Side by side when there is room, otherwise the buttons go below. */
    private fun fitWidth() {
        foot.orientation =
            if (resources.configuration.screenWidthDp >= 900) LinearLayout.HORIZONTAL else LinearLayout.VERTICAL
        val density = resources.displayMetrics.density
        val width = minOf(372, resources.configuration.screenWidthDp - 48)
        findViewById<View>(R.id.strip).apply {
            layoutParams = layoutParams.also { it.width = (width * density).toInt() }
        }
        placeStats()
        indicators.place()
    }

    // ---- The strip over the computer's screen ----

    private fun showStrip(visible: Boolean) {
        if (strip.isVisible == visible) return
        strip.isVisible = visible
        placeStats()
        indicators.place()
        if (!visible) return
        findViewById<TextView>(R.id.stripTitle).text = computerName()
        findViewById<ChoiceView>(R.id.touchChoice)
            .show(
                listOf(
                    TouchMode.ALL to getString(R.string.touch_all),
                    TouchMode.STYLUS to getString(R.string.touch_stylus),
                    TouchMode.OFF to getString(R.string.touch_off),
                ),
                settings.touchMode,
            ) {
                settings.touchMode = it
            }
        val wifi = wifiChoice
        val bitrate = if (wifi != null) settings.wifiBitrateMbps else settings.bitrateMbps
        findViewById<ChoiceView>(R.id.priorityChoice)
            .show(
                listOf(
                    8 to getString(R.string.priority_writing),
                    18 to getString(R.string.priority_balanced),
                    30 to getString(R.string.priority_sharp),
                ),
                if (wifi?.lowerQuality == true) 8 else nearestPriority(bitrate),
                ::setPriority,
            )
        findViewById<MaterialSwitch>(R.id.statsSwitch).apply {
            isChecked = settings.showStats
            setOnCheckedChangeListener { _, checked ->
                settings.showStats = checked
                placeStats()
            }
        }
        camera.stripOpened()
        // An accessory can be opened only once per plug, so it keeps this session.
        show(R.id.priorityNote, sessions.activeRequest is ConnectionRequest.UsbAccessory)
        findViewById<View>(R.id.closeStripButton).requestFocus()
    }

    /** The strip covers the usual corner, so the connection details move to the other one. */
    private fun placeStats() {
        statsText.isVisible =
            showsStats(
                on = settings.showStats,
                streaming = link == Link.STREAMING,
                stripOpen = strip.isVisible,
                windowWidthDp = resources.configuration.screenWidthDp,
            )
        val side = if (strip.isVisible) Gravity.END else Gravity.START
        statsText.updateLayoutParams<FrameLayout.LayoutParams> { gravity = Gravity.BOTTOM or side }
    }

    private fun setPriority(bitrateMbps: Int) {
        val wifi = wifiChoice
        if (wifi != null) {
            settings.wifiBitrateMbps = bitrateMbps
            wifiChoice = wifi.copy(lowerQuality = false)
        } else {
            settings.bitrateMbps = bitrateMbps
        }
        if (sessions.activeRequest !is ConnectionRequest.UsbAccessory) reopen()
    }

    /** Connects again to the same computer with what was just changed. */
    private fun reopen() {
        val request = wifiChoice ?: sessions.activeRequest ?: return
        showWaiting(null)
        link = Link.CONNECTED
        render()
        sessions.open(request)
    }

    // ---- A new computer ----

    override fun pairingChanged() {
        if (pairing.stage != PairingFlow.Stage.IDLE) problem = null
        render()
    }

    override fun paired(host: SavedHost) = connect(host)

    override fun chooseComputer(code: String, computers: List<HostDiscovery.Computer>) {
        MaterialAlertDialogBuilder(this)
            .setTitle(R.string.choose_computer)
            .setItems(computers.map { "${it.label}, ${it.endpoint.host}" }.toTypedArray()) { _, index ->
                pairing.submit(code, picked = computers[index])
            }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    override fun askAddress(code: String) =
        askAddress(getString(R.string.address_title), R.string.address_help) {
            pairing.submit(code, address = it)
        }

    private fun scanQrCode() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            camera.whenReleased(::launchScanner)
            return
        }
        // Say why before the system prompt; declining leaves the six boxes.
        MaterialAlertDialogBuilder(this)
            .setTitle(R.string.camera_title)
            .setMessage(R.string.camera_message)
            .setNegativeButton(R.string.cancel, null)
            .setPositiveButton(R.string.camera_continue) { _, _ ->
                cameraPermission.launch(Manifest.permission.CAMERA)
            }
            .show()
    }

    private fun launchScanner() {
        scanQr.launch(
            ScanOptions()
                .setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                .setPrompt(getString(R.string.scan_prompt))
                .setBeepEnabled(false)
                .setOrientationLocked(false)
        )
    }

    private fun showUsbHelp() {
        val samsung = if (state().samsung) getString(R.string.usb_help_samsung) else ""
        MaterialAlertDialogBuilder(this)
            .setTitle(R.string.usb_help_title)
            .setMessage(getString(R.string.usb_help_debugging) + samsung)
            .setPositiveButton(android.R.string.ok, null)
            .show()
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

    /**
     * What the user chose in this run. It outlives the activity, which a change of language or
     * theme recreates: a disconnected computer must not come back by itself then.
     */
    class Kept : ViewModel() {
        var stopped = false
        var wifiChoice: ConnectionRequest.Wifi? = null
        var lastWifiChoice: ConnectionRequest.Wifi? = null
        var provisionedPin: ByteArray? = null
        var cableHeld = false
    }

    companion object {
        const val ACTION_CONNECT_WIFI = "com.rokpolar.otter.sidecar.CONNECT_WIFI"
        const val EXTRA_HOST = "host"
        /** Sticky system broadcast for the USB cable to a host (not in the public SDK constants). */
        private const val ACTION_USB_STATE = "android.hardware.usb.action.USB_STATE"
        private const val EXTRA_USB_CONNECTED = "connected"
        private const val CABLE_TIMEOUT_MILLIS = 8_000L
        private const val REPLUG_MILLIS = 3_000L
    }
}
