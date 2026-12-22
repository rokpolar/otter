package com.rokpolar.otter.sidecar.ui

import android.content.pm.PackageManager
import androidx.activity.result.contract.ActivityResultContracts
import androidx.annotation.StringRes
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.rokpolar.otter.sidecar.R

/**
 * Asks for one permission when the user first needs it, and says what for before the system does.
 * Create it in onCreate.
 */
class PermissionFlow(
    private val activity: AppCompatActivity,
    private val permission: String,
    @StringRes private val title: Int,
    @StringRes private val message: Int,
) {
    enum class Answer {
        GRANTED,
        DENIED,
        /** The user went back before the system asked. */
        CANCELLED,
    }

    private var waiting: ((Answer) -> Unit)? = null
    private var explanation: AlertDialog? = null

    /** The system's question is on screen. To Android that looks like leaving the app. */
    var systemAsks = false
        private set

    private val launcher =
        activity.registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            systemAsks = false
            answer(if (granted) Answer.GRANTED else Answer.DENIED)
        }

    val granted: Boolean
        get() = ContextCompat.checkSelfPermission(activity, permission) == PackageManager.PERMISSION_GRANTED

    /** Calls [answered] once, unless [forget] comes first. */
    fun ask(answered: (Answer) -> Unit) {
        waiting = answered
        explanation =
            MaterialAlertDialogBuilder(activity)
                .setTitle(title)
                .setMessage(message)
                .setNegativeButton(R.string.cancel, null)
                .setPositiveButton(R.string.camera_continue) { _, _ ->
                    systemAsks = true
                    launcher.launch(permission)
                }
                .setOnDismissListener { if (!systemAsks) answer(Answer.CANCELLED) }
                .show()
    }

    /** The question no longer matters. */
    fun forget() {
        waiting = null
        explanation?.dismiss()
        explanation = null
    }

    private fun answer(answer: Answer) {
        val answered = waiting
        waiting = null
        answered?.invoke(answer)
    }
}
