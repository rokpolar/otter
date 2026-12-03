package com.rokpolar.otter.sidecar.input

import android.view.Gravity
import android.view.SurfaceView
import android.view.View
import android.widget.FrameLayout
import com.rokpolar.otter.sidecar.ui.InkOverlayView
import com.rokpolar.otter.sidecar.video.VideoViewport

/** Keeps [surfaceView] and [inkOverlay] aligned to the letterboxed/zoomed [VideoViewport]. */
internal class ViewportController(
    private val surfaceView: SurfaceView,
    private val inkOverlay: InkOverlayView,
) {
    private val viewport = VideoViewport()
    private var videoWidth = 0
    private var videoHeight = 0

    val isZoomed: Boolean
        get() = viewport.zoom > 1f

    fun attachLayoutListener() {
        (surfaceView.parent as? View)?.addOnLayoutChangeListener {
            _,
            left,
            top,
            right,
            bottom,
            oldLeft,
            oldTop,
            oldRight,
            oldBottom ->
            if (right - left != oldRight - oldLeft || bottom - top != oldBottom - oldTop) {
                fitVideo()
            }
        }
    }

    fun reset() {
        videoWidth = 0
        videoHeight = 0
        inkOverlay.clearAll()
    }

    fun applyAspectRatio(width: Int, height: Int) {
        videoWidth = width
        videoHeight = height
        fitVideo()
    }

    fun zoomAround(factor: Float, focalX: Float, focalY: Float) {
        val parent = surfaceView.parent as? View ?: return
        if (!viewport.zoomAround(factor, focalX, focalY, parent.width, parent.height)) return
        applyLayout()
    }

    fun panBy(dx: Float, dy: Float) {
        viewport.panBy(dx, dy)
        applyLayout()
    }

    private fun fitVideo() {
        val parent = surfaceView.parent as? View ?: return
        if (!viewport.letterbox(parent.width, parent.height, videoWidth, videoHeight)) return
        inkOverlay.clearAll()
        applyLayout()
    }

    private fun applyLayout() {
        val parent = surfaceView.parent as? View ?: return
        val frame = viewport.layout(parent.width, parent.height) ?: return
        for (view in listOf<View>(surfaceView, inkOverlay)) {
            val params = view.layoutParams as FrameLayout.LayoutParams
            if (params.width != frame.width || params.height != frame.height) {
                params.width = frame.width
                params.height = frame.height
                params.gravity = Gravity.CENTER
                view.layoutParams = params
            }
            view.translationX = frame.panX
            view.translationY = frame.panY
        }
    }
}
