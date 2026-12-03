package com.rokpolar.otter.sidecar.input

import android.annotation.SuppressLint
import android.content.Context
import android.view.MotionEvent
import android.view.SurfaceView
import android.view.View
import android.view.ViewConfiguration
import com.rokpolar.otter.sidecar.protocol.TouchAction
import com.rokpolar.otter.sidecar.protocol.TouchTool
import com.rokpolar.otter.sidecar.settings.AppSettings
import com.rokpolar.otter.sidecar.settings.TouchMode
import com.rokpolar.otter.sidecar.ui.InkOverlayView

/** Coordinates viewport layout, stylus input, finger gestures, and hover events on [surfaceView]. */
class SurfaceInput(
    context: Context,
    private val surfaceView: SurfaceView,
    inkOverlay: InkOverlayView,
    private val settings: AppSettings,
    private val touchSender: () -> TouchSender?,
) {
    private val viewConfig = ViewConfiguration.get(context)
    private val viewportController = ViewportController(surfaceView, inkOverlay)
    private val fingerHandler =
        FingerInputHandler(
            context = context,
            surfaceView = surfaceView,
            viewport = viewportController,
            settings = settings,
            viewConfig = viewConfig,
            touchSender = touchSender,
        )
    private val stylusHandler =
        StylusInputHandler(
            surfaceView = surfaceView,
            inkOverlay = inkOverlay,
            settings = settings,
            touchSlop = viewConfig.scaledTouchSlop.toFloat(),
            touchSender = touchSender,
            onStylusDown = { view, event -> fingerHandler.cancelForStylus(view, event) },
        )

    init {
        attachListeners()
        viewportController.attachLayoutListener()
    }

    fun onWaiting() {
        stylusHandler.reset()
        fingerHandler.reset()
        viewportController.reset()
    }

    fun applyAspectRatio(videoWidth: Int, videoHeight: Int) {
        viewportController.applyAspectRatio(videoWidth, videoHeight)
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun attachListeners() {
        surfaceView.setOnTouchListener { view, event ->
            stylusHandler.onTouch(view, event) ?: fingerHandler.onTouch(view, event)
        }
        surfaceView.setOnHoverListener { view, event ->
            if (event.actionMasked == MotionEvent.ACTION_HOVER_MOVE) {
                forwardHover(view, event)
            } else {
                false
            }
        }
    }

    private fun forwardHover(view: View, event: MotionEvent): Boolean {
        val sender = touchSender() ?: return false
        if (settings.touchMode == TouchMode.OFF) return false
        val width = view.width.toFloat()
        val height = view.height.toFloat()
        if (width <= 0 || height <= 0) return false
        val tool =
            when (event.getToolType(0)) {
                MotionEvent.TOOL_TYPE_STYLUS -> TouchTool.STYLUS
                MotionEvent.TOOL_TYPE_ERASER -> TouchTool.ERASER
                else ->
                    if (settings.touchMode == TouchMode.ALL) TouchTool.FINGER else return false
            }
        sender.send(TouchAction.HOVER, tool, event.x / width, event.y / height, 0f)
        return true
    }
}
