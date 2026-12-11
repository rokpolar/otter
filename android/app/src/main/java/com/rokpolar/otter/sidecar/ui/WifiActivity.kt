package com.rokpolar.otter.sidecar.ui

import android.content.ClipboardManager
import android.content.Intent
import android.os.Bundle
import android.text.format.DateUtils
import android.view.Gravity
import android.view.View
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.RadioGroup
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.google.android.material.button.MaterialButton
import com.rokpolar.otter.sidecar.MainActivity
import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.settings.AppSettings
import com.rokpolar.otter.sidecar.settings.TransportMode
import com.rokpolar.otter.sidecar.wifi.SavedHost
import com.rokpolar.otter.sidecar.wifi.WifiClient
import com.rokpolar.otter.sidecar.wifi.WifiContract
import com.rokpolar.otter.sidecar.wifi.WifiFailure
import com.rokpolar.otter.sidecar.wifi.WifiServices
import kotlin.concurrent.thread

/**
 * Minimal Wi-Fi screen (W2): choose USB or Wi-Fi, pair by pasting an `otter-pair:` code, and
 * connect to or forget saved computers. QR scanning and discovery come later (W3).
 */
class WifiActivity : AppCompatActivity() {
    private lateinit var settings: AppSettings
    private lateinit var input: EditText
    private lateinit var pairButton: MaterialButton
    private lateinit var pairStatus: TextView
    private lateinit var hostList: LinearLayout
    private lateinit var noHosts: TextView
    @Volatile private var pairing: WifiClient? = null
    private var destroyed = false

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
        pairButton.setOnClickListener { pair() }
    }

    override fun onResume() {
        super.onResume()
        showHosts()
    }

    override fun onDestroy() {
        destroyed = true
        pairing?.cancel()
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
        val client = WifiServices.client(this)
        pairing = client
        pairButton.isEnabled = false
        showPairStatus(R.string.wifi_pairing_wait)
        thread(name = "OtterWifiPairing", isDaemon = true) {
            val outcome = runCatching { client.pair(invitation, WifiServices.tabletLabel()) }
            runOnUiThread {
                if (destroyed) return@runOnUiThread
                pairing = null
                pairButton.isEnabled = true
                outcome
                    .onSuccess { host ->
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
                                WifiFailure.Kind.PIN_MISMATCH -> R.string.wifi_invalid_code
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
