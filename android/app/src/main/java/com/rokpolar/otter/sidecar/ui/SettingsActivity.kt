package com.rokpolar.otter.sidecar.ui

import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.view.View
import android.widget.ImageButton
import android.widget.RadioGroup
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.pm.PackageInfoCompat
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.materialswitch.MaterialSwitch
import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.diagnostics.DiagnosticsReport
import com.rokpolar.otter.sidecar.settings.AppSettings
import com.rokpolar.otter.sidecar.settings.ResolutionPreset
import com.rokpolar.otter.sidecar.settings.TouchMode

class SettingsActivity : AppCompatActivity() {
    private lateinit var settings: AppSettings

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_settings)
        settings = AppSettings(this)

        findViewById<ImageButton>(R.id.backButton).setOnClickListener { finish() }

        settings.lastHost?.let { caps ->
            findViewById<TextView>(R.id.hostNote).apply {
                text = caps.lastConnectionLabel(this@SettingsActivity)
                visibility = View.VISIBLE
            }
        }

        bindRadioGroup(
            group = findViewById(R.id.resolutionGroup),
            current = settings.resolutionPreset,
            mapping = RESOLUTION_BUTTONS,
            onSelected = { settings.resolutionPreset = it },
        )
        bindRadioGroup(
            group = findViewById(R.id.fpsGroup),
            current = settings.fps,
            mapping = FPS_BUTTONS,
            onSelected = { settings.fps = it },
        )
        bindRadioGroup(
            group = findViewById(R.id.bitrateGroup),
            current = settings.bitrateMbps,
            mapping = BITRATE_BUTTONS,
            onSelected = { settings.bitrateMbps = it },
        )
        bindRadioGroup(
            group = findViewById(R.id.touchGroup),
            current = settings.touchMode,
            mapping = TOUCH_BUTTONS,
            onSelected = { settings.touchMode = it },
        )

        findViewById<MaterialSwitch>(R.id.inkPreviewSwitch).apply {
            isChecked = settings.inkPreview
            setOnCheckedChangeListener { _, isChecked -> settings.inkPreview = isChecked }
        }
        findViewById<MaterialSwitch>(R.id.showStatsSwitch).apply {
            isChecked = settings.showStats
            setOnCheckedChangeListener { _, isChecked -> settings.showStats = isChecked }
        }
        findViewById<View>(R.id.shareDiagnosticsButton).setOnClickListener { shareDiagnostics() }
        findViewById<View>(R.id.licensesButton).setOnClickListener { showLicenses() }
    }

    private fun <T> bindRadioGroup(
        group: RadioGroup,
        current: T,
        mapping: List<Pair<Int, T>>,
        onSelected: (T) -> Unit,
    ) {
        val checkedId =
            mapping.firstOrNull { it.second == current }?.first ?: mapping.first().first
        group.check(checkedId)
        group.setOnCheckedChangeListener { _, id ->
            mapping.firstOrNull { it.first == id }?.second?.let(onSelected)
        }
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
                        "ink=${settings.inkPreview}",
                lastHost = settings.lastHost?.toString(),
            )
        val send =
            Intent(Intent.ACTION_SEND).apply {
                type = "text/plain"
                putExtra(Intent.EXTRA_SUBJECT, getString(R.string.share_diagnostics))
                putExtra(
                    Intent.EXTRA_TEXT,
                    DiagnosticsReport.build(facts, Diagnostics.recent()),
                )
            }
        startActivity(Intent.createChooser(send, getString(R.string.share_diagnostics)))
    }

    private companion object {
        val RESOLUTION_BUTTONS =
            listOf(
                R.id.resNative to ResolutionPreset.NATIVE,
                R.id.res1920 to ResolutionPreset.P1920,
                R.id.res1600 to ResolutionPreset.P1600,
                R.id.res1280 to ResolutionPreset.P1280,
            )
        val FPS_BUTTONS = listOf(R.id.fps60 to 60, R.id.fps30 to 30)
        val BITRATE_BUTTONS =
            listOf(
                R.id.bitrateMid to 18,
                R.id.bitrateLow to 8,
                R.id.bitrateHigh to 30,
            )
        val TOUCH_BUTTONS =
            listOf(
                R.id.touchAll to TouchMode.ALL,
                R.id.touchStylus to TouchMode.STYLUS,
                R.id.touchOff to TouchMode.OFF,
            )
    }
}
