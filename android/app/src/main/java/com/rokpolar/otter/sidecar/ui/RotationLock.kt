package com.rokpolar.otter.sidecar.ui

import android.app.Activity
import android.content.pm.ActivityInfo
import android.hardware.display.DisplayManager
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.view.OrientationEventListener
import androidx.core.content.ContextCompat

/**
 * Keeps the screen as it is during a connection, except that it follows the tablet upside down when
 * the system's auto-rotate is on.
 *
 * USER_LANDSCAPE and USER_PORTRAIT say the same, but large screens ignore them: always on Android 16
 * for apps that target it, and earlier where the manufacturer chose so. LOCKED holds everywhere, so
 * it is lifted just for the half turn. Used on the main thread.
 */
class RotationLock(private val activity: Activity) {
    private val handler = Handler(Looper.getMainLooper())
    private val displays = activity.getSystemService(DisplayManager::class.java)
    private var halfTurn: HalfTurn? = null
    private var angle = OrientationEventListener.ORIENTATION_UNKNOWN

    private val sensor =
        object : OrientationEventListener(activity) {
            override fun onOrientationChanged(orientation: Int) {
                angle = orientation
                update()
            }
        }

    /** A half turn does not change the configuration, so only the display reports it. */
    private val displayListener =
        object : DisplayManager.DisplayListener {
            override fun onDisplayAdded(displayId: Int) = Unit

            override fun onDisplayRemoved(displayId: Int) = Unit

            override fun onDisplayChanged(displayId: Int) = update()
        }

    private val recheck = Runnable { update() }

    fun lock() {
        stop()
        activity.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_LOCKED
        halfTurn = HalfTurn(screenRotation())
        displays.registerDisplayListener(displayListener, handler)
        sensor.enable()
    }

    /** The screen turns freely again. */
    fun unlock() {
        stop()
        activity.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
    }

    private fun stop() {
        if (halfTurn == null) return
        halfTurn = null
        sensor.disable()
        displays.unregisterDisplayListener(displayListener)
        handler.removeCallbacks(recheck)
        angle = OrientationEventListener.ORIENTATION_UNKNOWN
    }

    private fun update() {
        val turn = halfTurn ?: return
        val now = SystemClock.uptimeMillis()
        val turns =
            turn.allows(angle, screenRotation(), now) &&
                autoRotates() &&
                // The system places windows that share the screen.
                !activity.isInMultiWindowMode
        // FULL_USER, not USER: phones leave out upside-down portrait otherwise.
        val wanted =
            if (turns) ActivityInfo.SCREEN_ORIENTATION_FULL_USER else ActivityInfo.SCREEN_ORIENTATION_LOCKED
        if (activity.requestedOrientation != wanted) activity.requestedOrientation = wanted
        // The sensor stays silent while the tablet is held still, and the display may report the turn
        // before the new rotation can be read.
        handler.removeCallbacks(recheck)
        if (turns || turn.isSettling(now)) handler.postDelayed(recheck, HalfTurn.SETTLE_MILLIS)
    }

    private fun screenRotation() = ContextCompat.getDisplayOrDefault(activity).rotation

    private fun autoRotates() =
        Settings.System.getInt(activity.contentResolver, Settings.System.ACCELEROMETER_ROTATION, 0) == 1
}
