package com.rokpolar.otter.sidecar.ui

import android.content.Context
import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.protocol.HostCaps
import com.rokpolar.otter.sidecar.protocol.HostOs

/** What to call a computer that hasn't told us its name (it does over Wi-Fi). */
fun HostCaps.computerName(context: Context): String =
    context.getString(
        when (os) {
            HostOs.MACOS -> R.string.host_mac
            HostOs.WINDOWS -> R.string.host_windows
            HostOs.LINUX -> R.string.host_linux
            HostOs.UNKNOWN -> R.string.host_unknown
        }
    )

/** "Windows, extended, pen as a pointer" */
fun HostCaps.lastConnectionLabel(context: Context): String {
    val mode = context.getString(if (extended) R.string.host_extended else R.string.host_mirrored)
    val pen =
        context.getString(
            when {
                !input -> R.string.host_display_only
                pressure -> R.string.host_pen_pressure
                else -> R.string.host_pen_pointer
            }
        )
    return context.getString(R.string.last_host, computerName(context), mode, pen)
}
