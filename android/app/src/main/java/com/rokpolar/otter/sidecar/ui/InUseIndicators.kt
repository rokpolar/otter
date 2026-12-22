package com.rokpolar.otter.sidecar.ui

import android.view.Gravity
import android.view.View
import android.widget.FrameLayout
import android.widget.LinearLayout
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.children
import androidx.core.view.isVisible
import androidx.core.view.updateLayoutParams
import androidx.core.view.updatePadding
import com.rokpolar.otter.sidecar.R

/**
 * Where the buttons go that stay on screen while the camera or the microphone is in use, each with
 * its own way to turn it off.
 */
class InUseIndicators(private val activity: AppCompatActivity) {
    private val row: LinearLayout = activity.findViewById(R.id.inUse)
    private val strip: View = activity.findViewById(R.id.stripScreen)
    private val stripPadding = strip.paddingTop

    /** Beside the strip when there is room, otherwise the strip makes room for them. */
    fun place() {
        val narrow = activity.resources.configuration.screenWidthDp < BESIDE_STRIP_DP
        // One below the other where both wouldn't fit next to each other.
        row.orientation = if (narrow) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
        val rows = if (narrow) row.children.count { it.isVisible } else 0
        val room = rows * ROOM_DP * activity.resources.displayMetrics.density
        strip.updatePadding(top = stripPadding + room.toInt())
        val side = if (strip.isVisible && !narrow) Gravity.END else Gravity.CENTER_HORIZONTAL
        row.updateLayoutParams<FrameLayout.LayoutParams> { gravity = Gravity.TOP or side }
    }

    private companion object {
        const val BESIDE_STRIP_DP = 720
        const val ROOM_DP = 56
    }
}
