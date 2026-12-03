package com.rokpolar.otter.sidecar.ui

import android.content.Context
import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.protocol.HostCaps
import com.rokpolar.otter.sidecar.protocol.HostOs

/** "Last connection: Windows · Extended display · Pen works as a pointer" */
fun HostCaps.lastConnectionLabel(context: Context): String {
    val computer =
        context.getString(
            when (os) {
                HostOs.MACOS -> R.string.host_mac
                HostOs.WINDOWS -> R.string.host_windows
                HostOs.LINUX -> R.string.host_linux
                HostOs.UNKNOWN -> R.string.host_unknown
            }
        )
    val mode = context.getString(if (extended) R.string.host_extended else R.string.host_mirrored)
    val pen =
        context.getString(
            when {
                !input -> R.string.host_display_only
                pressure -> R.string.host_pen_pressure
                else -> R.string.host_pen_pointer
            }
        )
    return context.getString(R.string.last_host, computer, mode, pen)
}
