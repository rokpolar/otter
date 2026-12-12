package com.rokpolar.otter.sidecar.ui

import android.Manifest
import android.content.ClipboardManager
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.text.InputType
import android.text.format.DateUtils
import android.view.Gravity
import android.view.View
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.RadioGroup
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.isVisible
import com.google.android.material.button.MaterialButton
import com.google.android.material.materialswitch.MaterialSwitch
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import com.rokpolar.otter.sidecar.MainActivity
import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.settings.AppSettings
import com.rokpolar.otter.sidecar.settings.TransportMode
import com.rokpolar.otter.sidecar.wifi.HostDiscovery
import com.rokpolar.otter.sidecar.wifi.LocalPrefixes
import com.rokpolar.otter.sidecar.wifi.OtdcProber
import com.rokpolar.otter.sidecar.wifi.ManualAddress
import com.rokpolar.otter.sidecar.wifi.PairingTargets
import com.rokpolar.otter.sidecar.wifi.PinProbe
import com.rokpolar.otter.sidecar.wifi.SavedHost
import com.rokpolar.otter.sidecar.wifi.SubnetScanner
import com.rokpolar.otter.sidecar.wifi.WifiClient
import com.rokpolar.otter.sidecar.wifi.WifiContract
import com.rokpolar.otter.sidecar.wifi.WifiFailure
import com.rokpolar.otter.sidecar.wifi.WifiServices
import kotlin.concurrent.thread

/**
 * Choose USB or Wi-Fi, pair by six digits, scanning the QR code or pasting the
 * `otter-pair:` code, connect to, re-address or forget saved computers, opt in to auto-connect,
 * and scan the local network when discovery can't find a computer.
 *
 * The camera is asked for only when the user taps Scan QR code, after saying why; without it,
 * pasting the code works the same.
 */
class WifiActivity : AppCompatActivity() {
    private lateinit var settings: AppSettings
    private lateinit var input: EditText
    private lateinit var pinInput: EditText
    private lateinit var pinAddress: EditText
    private lateinit var pinButton: MaterialButton
    private lateinit var nearby: RadioGroup
    private val computers = PairingTargets()
    private var discovery: AutoCloseable? = null
    private var quick: OtdcProber? = null
    private var generation = 0
    private lateinit var pairButton: MaterialButton
    private lateinit var pairStatus: TextView
    private lateinit var hostList: LinearLayout
    private lateinit var noHosts: TextView
    private lateinit var scanNetworkButton: MaterialButton
    private lateinit var scanStatus: TextView
    @Volatile private var pairing: WifiClient? = null
    @Volatile private var scanner: SubnetScanner? = null
    private var destroyed = false

    private val scanQr =
        registerForActivityResult(ScanContract()) { result ->
            val text = result.contents ?: return@registerForActivityResult
            input.setText(text)
            pair()
        }

    private val cameraPermission =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) launchScanner() else cameraUnavailable()
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_wifi)
        settings = AppSettings(this)
        input = findViewById(R.id.invitationInput)
        pairButton = findViewById(R.id.pairButton)
        pairStatus = findViewById(R.id.pairStatus)
        hostList = findViewById(R.id.hostList)
        noHosts = findViewById(R.id.noHosts)

        findViewById<View>(R.id.backButton).setOnClickListener { finish() }
        val methods = findViewById<RadioGroup>(R.id.methodGroup)
        methods.check(if (settings.transportMode == TransportMode.WIFI) R.id.methodWifi else R.id.methodUsb)
        methods.setOnCheckedChangeListener { _, id ->
            settings.transportMode = if (id == R.id.methodWifi) TransportMode.WIFI else TransportMode.USB
        }
        findViewById<View>(R.id.pasteButton).setOnClickListener {
            val clip = getSystemService(ClipboardManager::class.java)?.primaryClip
            clip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(this)?.let { input.setText(it) }
        }
        pinInput = findViewById(R.id.pinInput)
        pinAddress = findViewById(R.id.pinAddress)
        nearby = findViewById(R.id.nearby)
        pinButton = findViewById(R.id.pinButton)
        pinButton.setOnClickListener { pairByCode() }
        pinInput.setOnEditorActionListener { _, action, _ ->
            if (action != android.view.inputmethod.EditorInfo.IME_ACTION_DONE) false else pinButton.performClick()
        }
        pairButton.setOnClickListener { pair() }

        val scanQrButton = findViewById<MaterialButton>(R.id.scanQrButton)
        scanQrButton.isVisible = packageManager.hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)
        scanQrButton.setOnClickListener { scanQrCode() }

        findViewById<MaterialSwitch>(R.id.autoConnectSwitch).apply {
            isChecked = settings.wifiAutoConnect
            setOnCheckedChangeListener { _, checked -> settings.wifiAutoConnect = checked }
        }
        scanNetworkButton = findViewById(R.id.scanNetworkButton)
        scanStatus = findViewById(R.id.scanStatus)
        scanNetworkButton.setOnClickListener { if (scanner == null) scanNetwork() else scanner?.cancel() }
    }

    // ---- QR code ----

    private fun scanQrCode() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            launchScanner()
            return
        }
        // Say why before the system prompt; declining keeps the paste path.
        AlertDialog.Builder(this)
            .setTitle(R.string.wifi_camera_title)
            .setMessage(R.string.wifi_camera_rationale)
            .setNegativeButton(R.string.wifi_not_now) { _, _ -> cameraUnavailable() }
            .setPositiveButton(R.string.wifi_continue) { _, _ -> cameraPermission.launch(Manifest.permission.CAMERA) }
            .show()
    }

    private fun launchScanner() {
        scanQr.launch(
            ScanOptions()
                .setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                .setPrompt(getString(R.string.wifi_scan_prompt))
                .setBeepEnabled(false)
                .setOrientationLocked(false)
        )
    }

    private fun cameraUnavailable() {
        showPairStatus(R.string.wifi_camera_denied)
        input.requestFocus()
    }

    // ---- Tier 3: user-triggered network scan ----

    private fun scanNetwork() {
        val prefixes = LocalPrefixes.current()
        if (prefixes.isEmpty()) {
            showScanStatus(getString(R.string.wifi_scan_no_network))
            return
        }
        val scan = SubnetScanner()
        scanner = scan
        scanNetworkButton.setText(R.string.wifi_scan_stop)
        showScanStatus(getString(R.string.wifi_scanning, prefixes.joinToString(", ") { "$it.x" }))
        thread(name = "OtterScanNetwork", isDaemon = true) {
            val store = WifiServices.store(this)
            val found = scan.scan(prefixes, LocalPrefixes.ownAddresses())
            val matched = mutableListOf<Pair<SavedHost, WifiContract.Endpoint>>()
            var unpaired: WifiContract.Endpoint? = null
            for (endpoint in found) {
                val pin = PinProbe.fetch(endpoint) ?: continue
                val host = store.find(pin)
                if (host == null) {
                    unpaired = unpaired ?: endpoint
                } else {
                    store.addEndpoints(host.pin, host.peerId, listOf(endpoint))
                    matched += host to endpoint
                }
            }
            Diagnostics.info(TAG, "Network scan: ${found.size} open, ${matched.size} saved")
            val firstUnpaired = unpaired
            runOnUiThread {
                if (destroyed) return@runOnUiThread
                scanner = null
                scanNetworkButton.setText(R.string.wifi_scan_network)
                showScanStatus(
                    when {
                        matched.isNotEmpty() ->
                            matched.joinToString("\n") { (host, at) -> getString(R.string.wifi_scan_found, host.label, at.host) }
                        firstUnpaired != null -> getString(R.string.wifi_scan_unpaired, firstUnpaired.host)
                        else -> getString(R.string.wifi_scan_none)
                    }
                )
                showHosts()
            }
        }
    }

    private fun showScanStatus(text: String) {
        scanStatus.visibility = View.VISIBLE
        scanStatus.text = text
    }

    // ---- #<last-octet> and manual addresses ----

    private fun editAddress(host: SavedHost) {
        val field =
            EditText(this).apply {
                hint = getString(R.string.wifi_address_hint)
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
                isSingleLine = true
                importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
            }
        val frame =
            LinearLayout(this).apply {
                setPadding(dp(24), dp(8), dp(24), 0)
                addView(field, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
            }
        val dialog =
            AlertDialog.Builder(this)
                .setTitle(getString(R.string.wifi_address_title, host.label))
                .setMessage(R.string.wifi_address_help)
                .setView(frame)
                .setNegativeButton(R.string.wifi_cancel, null)
                .setPositiveButton(R.string.wifi_connect, null)
                .show()
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            when (val result = ManualAddress.parse(field.text.toString(), LocalPrefixes.current())) {
                is ManualAddress.Result.Endpoints -> {
                    WifiServices.store(this).addEndpoints(host.pin, host.peerId, result.endpoints)
                    dialog.dismiss()
                    WifiServices.store(this).find(host.pin)?.let(::connect)
                }
                is ManualAddress.Result.Invalid ->
                    field.error =
                        getString(
                            if (result.problem == ManualAddress.Problem.NO_LOCAL_NETWORK) {
                                R.string.wifi_address_no_network
                            } else {
                                R.string.wifi_address_invalid
                            }
                        )
            }
        }
    }

    override fun onResume() {
        super.onResume()
        showHosts()
        val current = ++generation
        discovery = HostDiscovery(this).browse { host ->
            runOnUiThread { if (generation == current) found(host) }
        }
    }

    override fun onPause() {
        generation++
        discovery?.close()
        discovery = null
        quick?.cancel()
        quick = null
        pinButton.isEnabled = pairing == null
        computers.clear()
        nearby.removeAllViews()
        super.onPause()
    }

    private fun found(host: HostDiscovery.Computer) {
        if (!computers.update(host)) return
        val choice = computers.choice
        nearby.removeAllViews()
        for (computer in computers.rows) {
            val row = android.widget.RadioButton(this)
            row.id = View.generateViewId()
            row.minHeight = dp(48)
            row.text = getString(if (computer.pairingOpen) R.string.wifi_pin_ready else R.string.wifi_pin_host,
                computer.label, computer.endpoint.host)
            row.setTextColor(getColor(if (computer.pairingOpen) R.color.accent else R.color.text_secondary))
            row.setOnClickListener {
                computers.selected = computer.id
                pinAddress.text.clear()
            }
            nearby.addView(row)
            if (choice == computer) nearby.check(row.id)
        }
    }

    private fun pairByCode() {
        if (quick != null || pairing != null) return
        val code = ManualAddress.pairingCode(pinInput.text.toString())
        if (code == null) {
            pinInput.error = getString(R.string.wifi_pin_hint)
            return
        }
        val address = pinAddress.text.toString().trim()
        val manual = if (address.isEmpty()) null else {
            when (val result = ManualAddress.parse(address, LocalPrefixes.current())) {
                is ManualAddress.Result.Endpoints -> result.endpoints
                is ManualAddress.Result.Invalid -> {
                    pinAddress.error = getString(if (result.problem == ManualAddress.Problem.NO_LOCAL_NETWORK)
                        R.string.wifi_address_no_network else R.string.wifi_address_invalid)
                    return
                }
            }
        }
        val probe = OtdcProber(scheduleMs = listOf(0, 200), listenAfterLastMs = 350)
        quick = probe
        pinButton.isEnabled = false
        showPairStatus(R.string.wifi_pin_search)
        thread(name = "OtterPairProbe", isDaemon = true) {
            runCatching {
                probe.run { reply, source ->
                    val endpoint = WifiContract.Endpoint(source.hostAddress ?: return@run, reply.tcpPort)
                    runOnUiThread {
                        if (quick === probe) found(HostDiscovery.Computer(reply.hostHint, reply.label, endpoint, reply.pairingOpen))
                    }
                }
            }
            runOnUiThread {
                if (quick !== probe) return@runOnUiThread
                quick = null
                pinButton.isEnabled = true
                val matches = manual?.let(computers::matching)
                if (matches != null && matches.size > 1) {
                    showPairStatus(R.string.wifi_pin_choose)
                    return@runOnUiThread
                }
                val host = if (manual == null) computers.choice else matches?.singleOrNull()
                val endpoints = manual ?: host?.let(computers::endpoints)
                if (endpoints == null) {
                    showPairStatus(if (computers.rows.isEmpty()) R.string.wifi_pin_missing else R.string.wifi_pin_choose)
                    return@runOnUiThread
                }
                runPair { client ->
                    client.pairWithCode(endpoints, host?.hint, code, WifiServices.tabletLabel(), host?.label ?: endpoints.first().host)
                }
            }
        }
    }

    override fun onDestroy() {
        destroyed = true
        pairing?.cancel()
        scanner?.cancel()
        super.onDestroy()
    }

    private fun pair() {
        val invitation =
            try {
                WifiContract.parseInvitation(input.text.toString(), System.currentTimeMillis() / 1000)
            } catch (e: WifiContract.ContractException) {
                showPairStatus(
                    if (e.code == "expired_invitation") R.string.wifi_error_expired else R.string.wifi_invalid_code
                )
                return
            }
        runPair { client -> client.pair(invitation, WifiServices.tabletLabel()) }
    }

    private fun runPair(operation: (WifiClient) -> SavedHost) {
        if (pairing != null || quick != null) return
        pinButton.isEnabled = false
        val client = WifiServices.client(this)
        pairing = client
        pairButton.isEnabled = false
        showPairStatus(R.string.wifi_pairing_wait)
        thread(name = "OtterWifiPairing", isDaemon = true) {
            val outcome = runCatching { operation(client) }
            runOnUiThread {
                if (destroyed) return@runOnUiThread
                pairing = null
                pinButton.isEnabled = true
                pairButton.isEnabled = true
                outcome
                    .onSuccess { host ->
                        pinInput.text.clear()
                        input.text.clear()
                        pairStatus.visibility = View.GONE
                        Diagnostics.info(TAG, "Paired with ${host.label}")
                        connect(host)
                    }
                    .onFailure { error ->
                        val kind = (error as? WifiFailure)?.kind ?: WifiFailure.Kind.UNREACHABLE
                        Diagnostics.warn(TAG, "Pairing failed: $kind")
                        showPairStatus(
                            when (kind) {
                                WifiFailure.Kind.UNREACHABLE -> R.string.wifi_error_unreachable_pairing
                                // The code's pin didn't match the computer at its address.
                                WifiFailure.Kind.PIN_MISMATCH -> R.string.wifi_error_pin
                                else -> kind.message()
                            }
                        )
                        showHosts()
                    }
            }
        }
    }

    private fun showPairStatus(message: Int) {
        pairStatus.visibility = View.VISIBLE
        pairStatus.setText(message)
    }

    private fun connect(host: SavedHost) {
        settings.transportMode = TransportMode.WIFI
        startActivity(
            Intent(this, MainActivity::class.java)
                .setAction(MainActivity.ACTION_CONNECT_WIFI)
                .putExtra(MainActivity.EXTRA_HOST, host.id)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP)
        )
        finish()
    }

    private fun showHosts() {
        // Keep the heading and the empty-state line; rebuild the rows.
        while (hostList.childCount > 2) hostList.removeViewAt(2)
        val hosts = WifiServices.store(this).hosts()
        noHosts.visibility = if (hosts.isEmpty()) View.VISIBLE else View.GONE
        for (host in hosts) hostList.addView(row(host))
    }

    private fun row(host: SavedHost): View {
        val row =
            LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(12), 0, 0)
            }
        val text =
            LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
        text.addView(
            TextView(this).apply {
                this.text = host.label
                textSize = 16f
                setTextColor(ContextCompat.getColor(context, R.color.text_primary))
            }
        )
        text.addView(
            TextView(this).apply {
                this.text =
                    when {
                        !host.committed -> getString(R.string.wifi_pending)
                        host.lastConnectedMillis != null ->
                            getString(
                                R.string.wifi_last_connected,
                                DateUtils.getRelativeTimeSpanString(host.lastConnectedMillis),
                            )
                        else -> getString(R.string.wifi_never_connected)
                    }
                textSize = 13f
                setTextColor(ContextCompat.getColor(context, R.color.text_secondary))
            }
        )
        row.addView(text)
        row.addView(
            MaterialButton(this, null, androidx.appcompat.R.attr.borderlessButtonStyle).apply {
                setText(R.string.wifi_address)
                contentDescription = getString(R.string.wifi_address_title, host.label)
                setOnClickListener { editAddress(host) }
            }
        )
        row.addView(
            MaterialButton(this, null, androidx.appcompat.R.attr.borderlessButtonStyle).apply {
                setText(R.string.wifi_forget)
                setOnClickListener { confirmForget(host) }
            }
        )
        row.addView(
            MaterialButton(this).apply {
                setText(R.string.wifi_connect)
                setOnClickListener { connect(host) }
            }
        )
        return row
    }

    private fun confirmForget(host: SavedHost) {
        AlertDialog.Builder(this)
            .setTitle(getString(R.string.wifi_forget_title, host.label))
            .setMessage(R.string.wifi_forget_message)
            .setNegativeButton(R.string.wifi_cancel, null)
            .setPositiveButton(R.string.wifi_forget) { _, _ ->
                WifiServices.store(this).forget(host.pin)
                Diagnostics.info(TAG, "Forgot ${host.label}")
                showHosts()
            }
            .show()
    }

    private fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()

    private companion object {
        const val TAG = "Otter.Wifi"
    }
}
