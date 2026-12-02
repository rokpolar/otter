package com.rokpolar.otter.sidecar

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

class SettingsActivity : AppCompatActivity() {
    private lateinit var settings: AppSettings

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_settings)
        settings = AppSettings(this)

        findViewById<ImageButton>(R.id.backButton).setOnClickListener { finish() }

        val resolutionGroup = findViewById<RadioGroup>(R.id.resolutionGroup)
        val fpsGroup = findViewById<RadioGroup>(R.id.fpsGroup)
        val bitrateGroup = findViewById<RadioGroup>(R.id.bitrateGroup)
        val touchGroup = findViewById<RadioGroup>(R.id.touchGroup)
        val inkPreviewSwitch = findViewById<MaterialSwitch>(R.id.inkPreviewSwitch)
        val showStatsSwitch = findViewById<MaterialSwitch>(R.id.showStatsSwitch)
        settings.lastHost?.let { caps ->
            findViewById<TextView>(R.id.hostNote).apply {
                text = caps.lastConnectionLabel(this@SettingsActivity)
                visibility = View.VISIBLE
            }
        }

        resolutionGroup.check(
            when (settings.resolutionPreset) {
                AppSettings.RES_1920 -> R.id.res1920
                AppSettings.RES_1600 -> R.id.res1600
                AppSettings.RES_1280 -> R.id.res1280
                else -> R.id.resNative
            }
        )
        fpsGroup.check(if (settings.fps == 30) R.id.fps30 else R.id.fps60)
        bitrateGroup.check(
            when (settings.bitrateMbps) {
                8 -> R.id.bitrateLow
                30 -> R.id.bitrateHigh
                else -> R.id.bitrateMid
            }
        )
        touchGroup.check(
            when (settings.touchMode) {
                AppSettings.TOUCH_STYLUS -> R.id.touchStylus
                AppSettings.TOUCH_OFF -> R.id.touchOff
                else -> R.id.touchAll
            }
        )
        inkPreviewSwitch.isChecked = settings.inkPreview
        showStatsSwitch.isChecked = settings.showStats

        resolutionGroup.setOnCheckedChangeListener { _, checkedId ->
            settings.resolutionPreset = when (checkedId) {
                R.id.res1920 -> AppSettings.RES_1920
                R.id.res1600 -> AppSettings.RES_1600
                R.id.res1280 -> AppSettings.RES_1280
                else -> AppSettings.RES_NATIVE
            }
        }
        fpsGroup.setOnCheckedChangeListener { _, checkedId ->
            settings.fps = if (checkedId == R.id.fps30) 30 else 60
        }
        bitrateGroup.setOnCheckedChangeListener { _, checkedId ->
            settings.bitrateMbps = when (checkedId) {
                R.id.bitrateLow -> 8
                R.id.bitrateHigh -> 30
                else -> 18
            }
        }
        touchGroup.setOnCheckedChangeListener { _, checkedId ->
            settings.touchMode = when (checkedId) {
                R.id.touchStylus -> AppSettings.TOUCH_STYLUS
                R.id.touchOff -> AppSettings.TOUCH_OFF
                else -> AppSettings.TOUCH_ALL
            }
        }
        inkPreviewSwitch.setOnCheckedChangeListener { _, isChecked ->
            settings.inkPreview = isChecked
        }
        showStatsSwitch.setOnCheckedChangeListener { _, isChecked ->
            settings.showStats = isChecked
        }
        findViewById<View>(R.id.shareDiagnosticsButton).setOnClickListener { shareDiagnostics() }
        findViewById<View>(R.id.licensesButton).setOnClickListener { showLicenses() }
    }

    private fun showLicenses() {
        val notices = resources.openRawResource(R.raw.third_party_notices).bufferedReader().use { it.readText() }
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
                    "resolution=${settings.resolutionPreset} fps=${settings.fps} " +
                        "bitrate=${settings.bitrateMbps} touch=${settings.touchMode} " +
                        "ink=${settings.inkPreview}",
                lastHost = settings.lastHost?.toString(),
            )
        val send =
            Intent(Intent.ACTION_SEND).apply {
                type = "text/plain"
                putExtra(Intent.EXTRA_SUBJECT, getString(R.string.share_diagnostics))
                putExtra(Intent.EXTRA_TEXT, DiagnosticsReport.build(facts, Diagnostics.recent()))
            }
        startActivity(Intent.createChooser(send, getString(R.string.share_diagnostics)))
    }
}
