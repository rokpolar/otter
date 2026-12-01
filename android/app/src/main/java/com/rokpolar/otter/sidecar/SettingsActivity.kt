package com.rokpolar.otter.sidecar

import android.os.Bundle
import android.view.View
import android.widget.ImageButton
import android.widget.RadioGroup
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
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
    }
}
