package com.rokpolar.otter.sidecar.ui

import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.text.format.DateUtils
import android.view.Gravity
import android.view.LayoutInflater
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView
import androidx.annotation.LayoutRes
import androidx.annotation.StringRes
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.pm.PackageInfoCompat
import androidx.core.view.ViewCompat
import androidx.core.view.isVisible
import com.google.android.material.button.MaterialButton
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.materialswitch.MaterialSwitch
import com.rokpolar.otter.sidecar.MainActivity
import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.diagnostics.DiagnosticsReport
import com.rokpolar.otter.sidecar.settings.AppLanguage
import com.rokpolar.otter.sidecar.settings.AppSettings
import com.rokpolar.otter.sidecar.settings.ResolutionPreset
import com.rokpolar.otter.sidecar.settings.TouchMode
import com.rokpolar.otter.sidecar.wifi.LocalPrefixes
import com.rokpolar.otter.sidecar.wifi.PinProbe
import com.rokpolar.otter.sidecar.wifi.SavedHost
import com.rokpolar.otter.sidecar.wifi.SubnetScanner
import com.rokpolar.otter.sidecar.wifi.WifiContract
import com.rokpolar.otter.sidecar.wifi.WifiServices
import kotlin.concurrent.thread

/** Everything that isn't changed every day, on one page. */
class SettingsActivity : AppCompatActivity() {
    private lateinit var settings: AppSettings
    private lateinit var saved: LinearLayout
    private var scanner: SubnetScanner? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_settings)
        settings = AppSettings(this)
        findViewById<View>(R.id.backButton).setOnClickListener { finish() }
        val groups = findViewById<LinearLayout>(R.id.groups)
        groups.layoutParams =
            groups.layoutParams.also { it.width = dp(minOf(720, resources.configuration.screenWidthDp)) }
        groups.addView(languageGroup())
        saved = column()
        groups.addView(saved)
        groups.addView(pictureGroup(wifi = false))
        groups.addView(pictureGroup(wifi = true))
        groups.addView(screenGroup())
        groups.addView(inputGroup())
        groups.addView(helpGroup())
    }

    override fun onResume() {
        super.onResume()
        showSaved()
    }

    override fun onDestroy() {
        scanner?.cancel()
        super.onDestroy()
    }

    /** First and without a heading, so it can be found in a language one can't read. */
    private fun languageGroup(): LinearLayout {
        val group = column()
        val options = AppLanguage.options(getString(R.string.language_system))
        val names = options.map { it.second }.toTypedArray()
        val current = options.indexOfFirst { it.first == AppLanguage.current() }
        val language = button(R.string.language) {}
        language.text = names[current]
        language.setOnClickListener {
            MaterialAlertDialogBuilder(this)
                .setTitle(R.string.language)
                .setSingleChoiceItems(names, current) { dialog, index ->
                    dialog.dismiss()
                    if (index != current) AppLanguage.use(options[index].first)
                }
                .setNegativeButton(R.string.cancel, null)
                .show()
        }
        row(group, getString(R.string.language), language)
        return group
    }

    // ---- Saved computers ----

    private fun showSaved() {
        saved.removeAllViews()
        val hosts = WifiServices.store(this).hosts()
        saved.isVisible = hosts.isNotEmpty()
        if (hosts.isEmpty()) return
        heading(saved, R.string.section_saved)
        for (host in hosts) {
            val buttons = LinearLayout(this)
            buttons.addView(
                button(R.string.address) { changeAddress(host) }
                    .apply { contentDescription = getString(R.string.address_of, host.label) }
            )
            buttons.addView(space())
            buttons.addView(
                button(R.string.remove, R.layout.button_setting_remove) { confirmRemove(host) }
                    .apply { contentDescription = getString(R.string.remove_name, host.label) }
            )
            val last = host.lastConnectedMillis
            val note =
                when {
                    !host.committed -> getString(R.string.saved_pending)
                    last == null -> getString(R.string.saved_never)
                    else -> getString(R.string.saved_last, DateUtils.getRelativeTimeSpanString(last))
                }
            row(saved, host.label, buttons, note)
        }
        switchRow(saved, R.string.auto_connect, settings.wifiAutoConnect) { settings.wifiAutoConnect = it }
        val find = button(R.string.scan_start) {}
        val note = row(saved, getString(R.string.scan_network), find)
        find.setOnClickListener { if (scanner == null) scan(find, note) else scanner?.cancel() }
    }

    private fun changeAddress(host: SavedHost) {
        askAddress(getString(R.string.address_of, host.label), R.string.address_change_help) {
            WifiServices.store(this).addEndpoints(host.pin, host.peerId, it)
            startActivity(
                Intent(this, MainActivity::class.java)
                    .setAction(MainActivity.ACTION_CONNECT_WIFI)
                    .putExtra(MainActivity.EXTRA_HOST, host.id)
                    .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP)
            )
            finish()
        }
    }

    private fun confirmRemove(host: SavedHost) {
        MaterialAlertDialogBuilder(this)
            .setTitle(getString(R.string.remove_title, host.label))
            .setMessage(R.string.remove_message)
            .setNegativeButton(R.string.cancel, null)
            .setPositiveButton(R.string.remove_confirm) { _, _ ->
                WifiServices.store(this).forget(host.pin)
                Diagnostics.info(TAG, "Forgot ${host.label}")
                showSaved()
            }
            .show()
    }

    /** Looks for saved computers whose address changed and that discovery can't hear. */
    private fun scan(button: MaterialButton, note: TextView) {
        fun say(text: String) {
            note.isVisible = true
            note.text = text
        }
        val prefixes = LocalPrefixes.current()
        if (prefixes.isEmpty()) {
            say(getString(R.string.no_network))
            return
        }
        val current = SubnetScanner()
        scanner = current
        button.setText(R.string.scan_stop)
        say(getString(R.string.scanning, prefixes.joinToString(", ") { "$it.x" }))
        thread(name = "OtterScanNetwork", isDaemon = true) {
            val store = WifiServices.store(this)
            val found = current.scan(prefixes, LocalPrefixes.ownAddresses())
            val matched = mutableListOf<SavedHost>()
            var unpaired: WifiContract.Endpoint? = null
            for (endpoint in found) {
                val pin = PinProbe.fetch(endpoint) ?: continue
                val host = store.hosts().firstOrNull { it.matches(pin) }
                if (host == null) {
                    unpaired = unpaired ?: endpoint
                } else {
                    store.addEndpoints(host.pin, host.peerId, listOf(endpoint))
                    matched += host
                }
            }
            Diagnostics.info(TAG, "Network scan: ${found.size} open, ${matched.size} saved")
            val stranger = unpaired
            runOnUiThread {
                scanner = null
                if (isDestroyed) return@runOnUiThread
                button.setText(R.string.scan_start)
                say(
                    when {
                        matched.isNotEmpty() ->
                            matched.joinToString("\n") { getString(R.string.scan_found, it.label) }
                        stranger != null -> getString(R.string.scan_unpaired, stranger.host)
                        else -> getString(R.string.scan_none)
                    }
                )
            }
        }
    }

    // ---- Picture, input and help ----

    /** The cable and Wi-Fi keep their own picture settings, so one never floods the other. */
    private fun pictureGroup(wifi: Boolean): LinearLayout {
        val group = column()
        heading(
            group,
            if (wifi) R.string.section_wifi_picture else R.string.section_usb_picture,
            R.string.next_connection,
        )
        val profile = if (wifi) settings.wifiProfile else settings.usbProfile
        val presets = ResolutionPreset.entries
        val names =
            presets.map { preset ->
                when (preset) {
                    ResolutionPreset.NATIVE -> getString(R.string.resolution_native)
                    ResolutionPreset.FIT2560 -> getString(R.string.resolution_fit2560)
                    else -> preset.landscapeSize!!.let { "${it.first}×${it.second}" }
                }
            }
        val bitrates = listOf(8 to "8", 18 to "18", 30 to "30")
        val bitrate = ChoiceView(this)
        bitrate.contentDescription = getString(R.string.bitrate)
        lateinit var resolutionNote: TextView
        /** Over Wi-Fi the bitrate follows the resolution until the user picks one. */
        fun showResolution() {
            resolutionNote.isVisible = wifi && settings.wifiAbove1920
            val current = if (wifi) settings.wifiBitrateMbps else settings.bitrateMbps
            bitrate.show(bitrates, nearestPriority(current)) {
                if (wifi) settings.wifiBitrateMbps = it else settings.bitrateMbps = it
            }
        }
        var current = presets.indexOf(profile.resolution)
        val resolution = button(R.string.resolution) {}
        resolution.text = names[current]
        resolution.setOnClickListener {
            MaterialAlertDialogBuilder(this)
                .setTitle(R.string.resolution)
                .setSingleChoiceItems(names.toTypedArray(), current) { dialog, index ->
                    current = index
                    resolution.text = names[index]
                    if (wifi) settings.wifiResolutionPreset = presets[index]
                    else settings.resolutionPreset = presets[index]
                    showResolution()
                    dialog.dismiss()
                }
                .setNegativeButton(R.string.cancel, null)
                .show()
        }
        resolutionNote =
            row(group, getString(R.string.resolution), resolution, getString(R.string.resolution_computer_too))
        choiceRow(group, R.string.frame_rate, listOf(60 to "60", 30 to "30"), profile.fps) {
            if (wifi) settings.wifiFps = it else settings.fps = it
        }
        row(group, getString(R.string.bitrate), bitrate)
        showResolution()
        return group
    }

    /** What Otter draws over the computer's screen. */
    private fun screenGroup(): LinearLayout {
        val group = column()
        heading(group, R.string.section_screen)
        switchRow(group, R.string.show_stats, settings.showStats) { settings.showStats = it }
        return group
    }

    private fun inputGroup(): LinearLayout {
        val group = column()
        heading(group, R.string.section_input)
        val modes =
            listOf(
                TouchMode.ALL to getString(R.string.touch_all),
                TouchMode.STYLUS to getString(R.string.touch_stylus),
                TouchMode.OFF to getString(R.string.touch_off),
            )
        choiceRow(group, R.string.touch, modes, settings.touchMode) { settings.touchMode = it }
        switchRow(group, R.string.ink_preview, settings.inkPreview) { settings.inkPreview = it }
        return group
    }

    private fun helpGroup(): LinearLayout {
        val group = column()
        heading(group, R.string.section_help)
        settings.lastHost?.let {
            row(group, getString(R.string.last_connection), null, it.lastConnectionLabel(this))
        }
        val share = button(R.string.share, action = ::shareDiagnostics)
        row(group, getString(R.string.diagnostics), share)
        row(group, getString(R.string.open_source_licenses), button(R.string.show, action = ::showLicenses))
        return group
    }

    private fun showLicenses() {
        val notices =
            resources.openRawResource(R.raw.third_party_notices).bufferedReader().use {
                it.readText()
            }
        MaterialAlertDialogBuilder(this)
            .setTitle(R.string.open_source_licenses)
            .setMessage(notices)
            .setPositiveButton(android.R.string.ok, null)
            .show()
    }

    private fun shareDiagnostics() {
        val metrics = resources.displayMetrics
        val version =
            packageManager.getPackageInfo(packageName, 0).let {
                "${it.versionName} (${PackageInfoCompat.getLongVersionCode(it)})"
            }
        val facts =
            DiagnosticsReport.Facts(
                appVersion = version,
                android = "${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})",
                device = "${Build.MANUFACTURER} ${Build.MODEL}",
                screen = "${metrics.widthPixels}x${metrics.heightPixels} @ ${metrics.densityDpi} dpi",
                settings =
                    "resolution=${settings.resolutionPreset.key} fps=${settings.fps} " +
                        "bitrate=${settings.bitrateMbps} touch=${settings.touchMode.key} " +
                        "ink=${settings.inkPreview} " +
                        "wifi=${settings.wifiResolutionPreset.key}/${settings.wifiFps}/${settings.wifiBitrateMbps}",
                lastHost = settings.lastHost?.toString(),
            )
        val send =
            Intent(Intent.ACTION_SEND).apply {
                type = "text/plain"
                putExtra(Intent.EXTRA_SUBJECT, getString(R.string.diagnostics))
                putExtra(
                    Intent.EXTRA_TEXT,
                    DiagnosticsReport.build(facts, Diagnostics.recent()),
                )
            }
        startActivity(Intent.createChooser(send, getString(R.string.diagnostics)))
    }

    // ---- Building blocks ----

    private fun column() = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

    private fun heading(group: LinearLayout, @StringRes text: Int, @StringRes note: Int? = null) {
        val title = text(getString(text), R.style.OtterText_Label)
        title.setPadding(0, dp(28), 0, dp(4))
        ViewCompat.setAccessibilityHeading(title, true)
        group.addView(title)
        if (note != null) group.addView(small(getString(note)))
    }

    /** A setting: its name, an optional line below it, and its control. Returns the line. */
    private fun row(group: LinearLayout, name: String, control: View?, note: String = ""): TextView {
        if (group.childCount > 1 && group.getChildAt(group.childCount - 1) is LinearLayout) {
            val line = View(this)
            line.setBackgroundColor(getColor(R.color.line))
            group.addView(line, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(1)))
        }
        val words = column()
        words.addView(text(name, R.style.OtterText))
        val small = small(note)
        small.isVisible = note.isNotEmpty()
        words.addView(small)
        val row =
            LinearLayout(this).apply {
                gravity = Gravity.CENTER_VERTICAL
                minimumHeight = dp(64)
                setPadding(0, dp(8), 0, dp(8))
            }
        row.addView(words, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        if (control != null) {
            row.addView(space())
            row.addView(control)
        }
        group.addView(row)
        return small
    }

    private fun <T> choiceRow(
        group: LinearLayout,
        @StringRes name: Int,
        options: List<Pair<T, String>>,
        current: T,
        picked: (T) -> Unit,
    ) {
        val choice = ChoiceView(this)
        choice.contentDescription = getString(name)
        choice.show(options, current, picked)
        row(group, getString(name), choice)
    }

    private fun switchRow(group: LinearLayout, @StringRes name: Int, on: Boolean, switched: (Boolean) -> Unit) {
        val switch = MaterialSwitch(this)
        switch.contentDescription = getString(name)
        switch.isChecked = on
        switch.setOnCheckedChangeListener { _, checked -> switched(checked) }
        row(group, getString(name), switch)
    }

    private fun button(
        @StringRes text: Int,
        @LayoutRes layout: Int = R.layout.button_setting,
        action: () -> Unit,
    ) =
        (LayoutInflater.from(this).inflate(layout, null) as MaterialButton).apply {
            setText(text)
            setOnClickListener { action() }
        }

    private fun text(text: String, style: Int) =
        TextView(this, null, 0, style).also { it.text = text }

    private fun small(text: String) =
        text(text, R.style.OtterText).apply {
            textSize = 14f
            setTextColor(getColor(R.color.ink_muted))
        }

    private fun space() = View(this).apply { layoutParams = LinearLayout.LayoutParams(dp(12), 1) }

    private fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()

    private companion object {
        const val TAG = "Otter.Settings"
    }
}
