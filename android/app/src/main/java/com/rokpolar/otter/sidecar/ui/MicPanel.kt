package com.rokpolar.otter.sidecar.ui

import android.Manifest
import android.view.View
import android.widget.TextView
import androidx.annotation.StringRes
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.isVisible
import com.google.android.material.snackbar.Snackbar
import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.input.UplinkWriter
import com.rokpolar.otter.sidecar.mic.AudioRecordSource
import com.rokpolar.otter.sidecar.mic.MicController
import com.rokpolar.otter.sidecar.mic.MicState
import com.rokpolar.otter.sidecar.protocol.MicControl

/**
 * The microphone part of the strip, and the button that stays on screen while the microphone is in
 * use. Only a tap in the strip turns the microphone on. Create it in onCreate: it asks for the
 * permission.
 */
class MicPanel(
    private val activity: AppCompatActivity,
    private val indicators: InUseIndicators,
    private val uplink: () -> UplinkWriter?,
) {
    private val section: View = activity.findViewById(R.id.micSection)
    private val choice: ChoiceView = activity.findViewById(R.id.micChoice)
    private val note: TextView = activity.findViewById(R.id.micNote)
    private val indicator: View = activity.findViewById(R.id.micIndicator)
    private val strip: View = activity.findViewById(R.id.stripScreen)
    private val source = AudioRecordSource(activity)
    private val controller = MicController(source, { activity.runOnUiThread(it) }, ::changed)
    private val permission =
        PermissionFlow(activity, Manifest.permission.RECORD_AUDIO, R.string.mic_title, R.string.mic_message)

    /** This connection's computer has a virtual microphone ready. */
    private var offered = false
    /** What the choice shows, so that it is rebuilt only when it is wrong. */
    private var shown: Boolean? = null

    val systemAsks: Boolean
        get() = permission.systemAsks

    init {
        indicator.setOnClickListener { turnOff() }
    }

    /** The computer said what it can do. */
    fun offer(available: Boolean) {
        if (available == offered) return
        if (!available) {
            stop()
        } else {
            offered = true
            render()
        }
    }

    /** Leaves everything else as it is. */
    fun turnOff() = controller.stop()

    /** The connection or the user's stay in the app is over, or about to be. Safe to repeat. */
    fun stop() {
        controller.stop()
        offered = false
        permission.forget()
        render()
    }

    fun onControl(control: MicControl) = controller.onControl(control)

    private fun pick(on: Boolean) {
        shown = on
        when {
            !on -> controller.stop()
            permission.granted -> start()
            else ->
                permission.ask { answer ->
                    when {
                        !offered || answer == PermissionFlow.Answer.CANCELLED -> render()
                        answer == PermissionFlow.Answer.GRANTED -> start()
                        else -> render(R.string.mic_denied)
                    }
                }
        }
    }

    private fun start() {
        val connection = uplink()
        if (offered && connection != null) controller.start(connection) else render()
    }

    private fun changed(state: MicState) {
        render()
        // Without the strip, a microphone that turned itself off would go unnoticed.
        val problem = state.problem ?: return
        if (!strip.isVisible) Snackbar.make(strip.rootView, problem.message(), PROBLEM_MILLIS).show()
    }

    private fun render(@StringRes message: Int? = null) {
        val state = controller.state
        indicator.isVisible = state.inUse
        indicators.place()
        section.isVisible = offered
        if (!offered) return
        choice.isVisible = source.available
        if (shown != state.inUse) {
            shown = state.inUse
            val options = listOf(false to R.string.touch_off, true to R.string.mic_turn_on)
            choice.show(options.map { (on, text) -> on to activity.getString(text) }, state.inUse, ::pick)
        }
        note.setText(
            when {
                message != null -> message
                !source.available -> R.string.mic_none
                state.problem != null -> state.problem.message()
                state.phase == MicState.Phase.STARTING -> R.string.mic_starting
                state.phase == MicState.Phase.ON -> R.string.mic_on
                else -> R.string.mic_off
            }
        )
    }

    private fun MicState.Problem.message() =
        when (this) {
            MicState.Problem.NO_PERMISSION -> R.string.mic_denied
            MicState.Problem.TAKEN -> R.string.mic_taken
            MicState.Problem.COMPUTER -> R.string.mic_computer
            MicState.Problem.FAILED -> R.string.mic_failed
        }

    private companion object {
        const val PROBLEM_MILLIS = 8_000
    }
}
