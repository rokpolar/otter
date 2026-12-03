package com.rokpolar.otter.sidecar.input

import android.content.Context
import android.os.SystemClock
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.SurfaceView
import android.view.View
import android.view.ViewConfiguration
import com.rokpolar.otter.sidecar.protocol.GestureKind
import com.rokpolar.otter.sidecar.protocol.GesturePhase
import com.rokpolar.otter.sidecar.protocol.TouchAction
import com.rokpolar.otter.sidecar.protocol.TouchTool
import com.rokpolar.otter.sidecar.settings.AppSettings
import com.rokpolar.otter.sidecar.settings.TouchMode

/**
 * Handles single-finger gestures (tap, scroll, fling, hold-to-right-click), two-finger pinch/pan,
 * and legacy finger-mouse forwarding for hosts that do not advertise GESTURE capability.
 */
internal class FingerInputHandler(
    context: Context,
    private val surfaceView: SurfaceView,
    private val viewport: ViewportController,
    private val settings: AppSettings,
    viewConfig: ViewConfiguration,
    private val touchSender: () -> TouchSender?,
) {
    private var gestureActive = false
    private var fingerMouseDown = false
    private var fingerGestures = false
    private var lastFocalX = 0f
    private var lastFocalY = 0f
    private var focalRawX = 0f
    private var focalRawY = 0f

    private val scaleDetector =
        ScaleGestureDetector(
                context,
                object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
                    override fun onScale(detector: ScaleGestureDetector): Boolean {
                        viewport.zoomAround(detector.scaleFactor, focalRawX, focalRawY)
                        return true
                    }
                },
            )
            .apply { isQuickScaleEnabled = false }

    private val fingers =
        FingerGestures(
            viewConfig.scaledTouchSlop.toFloat(),
            viewConfig.scaledMinimumFlingVelocity / 1000f,
            object : FingerGestures.Output {
                override fun click(x: Float, y: Float) {
                    val (nx, ny) = normalized(x, y) ?: return
                    val sender = touchSender() ?: return
                    sender.send(TouchAction.DOWN, TouchTool.FINGER, nx, ny, 1f)
                    sender.send(TouchAction.UP, TouchTool.FINGER, nx, ny, 0f)
                }

                override fun secondaryClick(x: Float, y: Float) {
                    val (nx, ny) = normalized(x, y) ?: return
                    touchSender()
                        ?.sendGesture(
                            GestureKind.SECONDARY_CLICK,
                            GesturePhase.BEGAN,
                            nx,
                            ny,
                            0f,
                            0f,
                        )
                }

                override fun scroll(phase: Int, x: Float, y: Float, dx: Float, dy: Float) {
                    val (nx, ny) = normalized(x, y) ?: return
                    touchSender()
                        ?.sendGesture(
                            GestureKind.SCROLL,
                            phase,
                            nx,
                            ny,
                            dx / surfaceView.width,
                            dy / surfaceView.height,
                        )
                }
            },
        )

    private val holdTimer = Runnable {
        if (fingers.hold()) surfaceView.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
    }

    private val glide =
        object : Runnable {
            override fun run() {
                if (fingers.momentumFrame(SystemClock.uptimeMillis())) {
                    surfaceView.postOnAnimation(this)
                }
            }
        }

    fun reset() {
        fingerMouseDown = false
        gestureActive = false
        cancelActiveGesture()
    }

    fun cancelForStylus(view: View, event: MotionEvent) {
        cancelActiveGesture()
        if (fingerMouseDown) {
            forwardFingerMouse(view, event, TouchAction.UP)
            fingerMouseDown = false
        }
    }

    fun cancelActiveGesture() {
        surfaceView.removeCallbacks(holdTimer)
        surfaceView.removeCallbacks(glide)
        fingers.cancel()
    }

    fun onTouch(view: View, event: MotionEvent): Boolean {
        val sender = touchSender()
        val forwardsFinger = settings.touchMode == TouchMode.ALL && sender != null

        val focal = rawFocal(event)
        focalRawX = focal.first
        focalRawY = focal.second
        scaleDetector.onTouchEvent(event)

        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                gestureActive = false
                lastFocalX = focal.first
                lastFocalY = focal.second
                cancelActiveGesture()
                fingerGestures = forwardsFinger && sender?.hostGestures == true
                if (fingerGestures) {
                    fingers.down(event.x, event.y, event.eventTime)
                    view.postDelayed(holdTimer, ViewConfiguration.getLongPressTimeout().toLong())
                } else if (forwardsFinger) {
                    forwardFingerMouse(view, event, TouchAction.DOWN)
                    fingerMouseDown = true
                }
            }
            MotionEvent.ACTION_POINTER_DOWN -> {
                cancelActiveGesture()
                if (fingerMouseDown) {
                    forwardFingerMouse(view, event, TouchAction.UP)
                    fingerMouseDown = false
                }
                gestureActive = true
                lastFocalX = focal.first
                lastFocalY = focal.second
            }
            MotionEvent.ACTION_POINTER_UP -> {
                lastFocalX = focal.first
                lastFocalY = focal.second
            }
            MotionEvent.ACTION_MOVE -> {
                if (fingerMouseDown) {
                    forwardFingerMouse(view, event, TouchAction.MOVE)
                } else if (fingerGestures && !gestureActive) {
                    fingers.move(event.x, event.y, event.eventTime)
                    if (!fingers.pending) view.removeCallbacks(holdTimer)
                } else if (viewport.isZoomed && (gestureActive || !forwardsFinger)) {
                    viewport.panBy(focal.first - lastFocalX, focal.second - lastFocalY)
                }
                lastFocalX = focal.first
                lastFocalY = focal.second
            }
            MotionEvent.ACTION_UP,
            MotionEvent.ACTION_CANCEL -> {
                view.removeCallbacks(holdTimer)
                if (fingerGestures && !gestureActive) {
                    if (event.actionMasked == MotionEvent.ACTION_CANCEL) {
                        fingers.cancel()
                    } else if (fingers.up(event.x, event.y, event.eventTime)) {
                        view.postOnAnimation(glide)
                    }
                }
                if (fingerMouseDown) {
                    forwardFingerMouse(view, event, TouchAction.UP)
                    fingerMouseDown = false
                }
                gestureActive = false
            }
        }
        return true
    }

    private fun forwardFingerMouse(view: View, event: MotionEvent, action: Int) {
        val sender = touchSender() ?: return
        val width = view.width.toFloat()
        val height = view.height.toFloat()
        if (width <= 0 || height <= 0) return
        val pressure = if (action == TouchAction.UP) 0f else event.pressure
        sender.send(action, TouchTool.FINGER, event.x / width, event.y / height, pressure)
    }

    private fun normalized(x: Float, y: Float): Pair<Float, Float>? {
        val width = surfaceView.width.toFloat()
        val height = surfaceView.height.toFloat()
        if (width <= 0 || height <= 0) return null
        return (x / width) to (y / height)
    }

    private fun rawFocal(event: MotionEvent): Pair<Float, Float> {
        var sx = 0f
        var sy = 0f
        var count = 0
        val skip =
            if (event.actionMasked == MotionEvent.ACTION_POINTER_UP) event.actionIndex else -1
        for (i in 0 until event.pointerCount) {
            if (i == skip) continue
            sx += event.getRawX(i)
            sy += event.getRawY(i)
            count++
        }
        return if (count == 0) 0f to 0f else (sx / count) to (sy / count)
    }
}
