package com.rokpolar.otter.sidecar.ui

import android.Manifest
import android.content.pm.PackageManager
import android.hardware.display.DisplayManager
import android.view.Display
import android.view.Gravity
import android.view.Surface
import android.view.View
import android.widget.FrameLayout
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.annotation.StringRes
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.isVisible
import androidx.core.view.updateLayoutParams
import androidx.core.view.updatePadding
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.snackbar.Snackbar
import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.camera.Camera2Source
import com.rokpolar.otter.sidecar.camera.CameraController
import com.rokpolar.otter.sidecar.camera.CameraState
import com.rokpolar.otter.sidecar.input.UplinkWriter
import com.rokpolar.otter.sidecar.protocol.CameraControl
import com.rokpolar.otter.sidecar.protocol.CameraFacing

/**
 * The camera part of the strip, and the button that stays on screen while the camera is in use.
 * Only a tap in the strip turns the camera on. Create it in onCreate: it asks for the permission.
 */
class CameraPanel(private val activity: AppCompatActivity, private val uplink: () -> UplinkWriter?) {
    private val section: View = activity.findViewById(R.id.cameraSection)
    private val choice: ChoiceView = activity.findViewById(R.id.cameraChoice)
    private val note: TextView = activity.findViewById(R.id.cameraNote)
    private val indicator: View = activity.findViewById(R.id.cameraIndicator)
    private val strip: View = activity.findViewById(R.id.stripScreen)
    private val stripPadding = strip.paddingTop
    private val display =
        activity.getSystemService(DisplayManager::class.java).getDisplay(Display.DEFAULT_DISPLAY)
    private val source = Camera2Source(activity) { display?.rotation ?: Surface.ROTATION_0 }
    private val controller = CameraController(source, { activity.runOnUiThread(it) }, ::changed)

    /** This connection's computer has a virtual camera ready. */
    private var offered = false
    private var facings = emptyList<CameraFacing>()
    /** Picked, but waiting for the user to answer about the permission. */
    private var asked: CameraFacing? = null
    private var explanation: AlertDialog? = null
    /** What the choice shows, so that it is rebuilt only when it is wrong. */
    private var shown: Pair<List<CameraFacing>, CameraFacing?>? = null

    private val permission =
        activity.registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            val facing = asked
            asked = null
            when {
                facing == null || !offered -> render()
                granted -> start(facing)
                else -> render(R.string.webcam_denied)
            }
        }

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

    /** Leaves everything else as it is: asking for the permission also counts as leaving the app. */
    fun turnOff() = controller.stop()

    /** The connection or the user's stay in the app is over, or about to be. Safe to repeat. */
    fun stop() {
        controller.stop()
        offered = false
        asked = null
        explanation?.dismiss()
        explanation = null
        render()
    }

    fun onControl(control: CameraControl) = controller.onControl(control)

    /** For the QR scanner, which can't open a camera that is still closing. */
    fun whenReleased(block: () -> Unit) = controller.whenReleased(block)

    fun release() {
        controller.stop()
        source.release()
    }

    fun stripOpened() {
        facings = source.facings()
        render()
    }

    /** Beside the strip when there is room, otherwise the strip makes room for the indicator. */
    fun place() {
        val narrow = activity.resources.configuration.screenWidthDp < BESIDE_STRIP_DP
        val room = if (narrow && indicator.isVisible) ROOM_DP * activity.resources.displayMetrics.density else 0f
        strip.updatePadding(top = stripPadding + room.toInt())
        val side = if (strip.isVisible && !narrow) Gravity.END else Gravity.CENTER_HORIZONTAL
        indicator.updateLayoutParams<FrameLayout.LayoutParams> { gravity = Gravity.TOP or side }
    }

    private fun pick(facing: CameraFacing?) {
        shown = facings to facing
        when {
            facing == null -> controller.stop()
            allowed() -> start(facing)
            else -> ask(facing)
        }
    }

    private fun allowed() =
        ContextCompat.checkSelfPermission(activity, Manifest.permission.CAMERA) ==
            PackageManager.PERMISSION_GRANTED

    /** Says what for before the system asks. */
    private fun ask(facing: CameraFacing) {
        explanation =
            MaterialAlertDialogBuilder(activity)
                .setTitle(R.string.webcam_title)
                .setMessage(R.string.webcam_message)
                .setNegativeButton(R.string.cancel, null)
                .setPositiveButton(R.string.camera_continue) { _, _ ->
                    asked = facing
                    permission.launch(Manifest.permission.CAMERA)
                }
                .setOnDismissListener { if (asked == null) render() }
                .show()
    }

    private fun start(facing: CameraFacing) {
        val connection = uplink()
        if (offered && connection != null) controller.start(facing, connection) else render()
    }

    private fun changed(state: CameraState) {
        render()
        // Without the strip, a camera that turned itself off would go unnoticed.
        val problem = state.problem ?: return
        if (!strip.isVisible) Snackbar.make(strip.rootView, problem.message(), PROBLEM_MILLIS).show()
    }

    private fun render(@StringRes message: Int? = null) {
        val state = controller.state
        indicator.isVisible = state.inUse
        place()
        section.isVisible = offered
        if (!offered) return
        choice.isVisible = facings.isNotEmpty()
        val current = facings to state.facing
        if (shown != current) {
            shown = current
            val off: Pair<CameraFacing?, String> = null to activity.getString(R.string.touch_off)
            choice.show(listOf(off) + facings.map { it to activity.getString(it.title()) }, state.facing, ::pick)
        }
        note.setText(
            when {
                message != null -> message
                facings.isEmpty() -> R.string.webcam_none
                state.problem != null -> state.problem.message()
                state.phase == CameraState.Phase.STARTING -> R.string.webcam_starting
                state.phase == CameraState.Phase.ON -> R.string.webcam_on
                else -> R.string.webcam_off
            }
        )
    }

    private fun CameraFacing.title() =
        when (this) {
            CameraFacing.FRONT -> R.string.webcam_front
            CameraFacing.BACK -> R.string.webcam_back
            CameraFacing.EXTERNAL -> R.string.webcam_external
        }

    private fun CameraState.Problem.message() =
        when (this) {
            CameraState.Problem.NO_PERMISSION -> R.string.webcam_denied
            CameraState.Problem.TAKEN -> R.string.webcam_taken
            CameraState.Problem.HOT -> R.string.webcam_hot
            CameraState.Problem.COMPUTER -> R.string.webcam_computer
            CameraState.Problem.FAILED -> R.string.webcam_failed
        }

    private companion object {
        const val BESIDE_STRIP_DP = 720
        const val ROOM_DP = 48
        const val PROBLEM_MILLIS = 8_000
    }
}
