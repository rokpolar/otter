package com.rokpolar.otter.sidecar.ui

import android.app.Activity
import android.text.InputType
import android.view.View
import android.view.WindowManager
import android.widget.FrameLayout
import androidx.annotation.StringRes
import androidx.appcompat.app.AlertDialog
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.textfield.TextInputEditText
import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.wifi.LocalPrefixes
import com.rokpolar.otter.sidecar.wifi.ManualAddress
import com.rokpolar.otter.sidecar.wifi.WifiContract

/** Asks for a computer's address, like `#123` or `192.168.0.7`, until it is one or is cancelled. */
fun Activity.askAddress(
    title: String,
    @StringRes help: Int,
    entered: (List<WifiContract.Endpoint>) -> Unit,
) {
    val field =
        TextInputEditText(this).apply {
            setHint(R.string.address_hint)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            isSingleLine = true
            importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
        }
    val side = (24 * resources.displayMetrics.density).toInt()
    val frame = FrameLayout(this).apply { setPadding(side, side / 3, side, 0) }
    frame.addView(field)
    val dialog =
        MaterialAlertDialogBuilder(this)
            .setTitle(title)
            .setMessage(help)
            .setView(frame)
            .setNegativeButton(R.string.cancel, null)
            .setPositiveButton(R.string.connect, null)
            .create()
    dialog.window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_VISIBLE)
    dialog.show()
    field.requestFocus()
    // Set after show(), so a wrong address keeps the dialog open.
    dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
        when (val result = ManualAddress.parse(field.text.toString(), LocalPrefixes.current())) {
            is ManualAddress.Result.Endpoints -> {
                dialog.dismiss()
                entered(result.endpoints)
            }
            is ManualAddress.Result.Invalid -> {
                val offline = result.problem == ManualAddress.Problem.NO_LOCAL_NETWORK
                field.error = getString(if (offline) R.string.no_network else R.string.address_invalid)
            }
        }
    }
}
