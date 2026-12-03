package com.rokpolar.otter.sidecar.video

import kotlin.math.max
import kotlin.math.min

/** Letterboxed video geometry. Zoom stays in 1..4. Pan is clamped when a frame is laid out. */
class VideoViewport {
    var baseWidth: Int = 0
        private set

    var baseHeight: Int = 0
        private set

    var zoom: Float = 1f
        private set

    var panX: Float = 0f
        private set

    var panY: Float = 0f
        private set

    fun letterbox(parentWidth: Int, parentHeight: Int, videoWidth: Int, videoHeight: Int): Boolean {
        if (parentWidth == 0 || parentHeight == 0 || videoWidth == 0 || videoHeight == 0) {
            return false
        }
        val scale = min(parentWidth.toFloat() / videoWidth, parentHeight.toFloat() / videoHeight)
        baseWidth = (videoWidth * scale).toInt()
        baseHeight = (videoHeight * scale).toInt()
        zoom = 1f
        panX = 0f
        panY = 0f
        return true
    }

    fun layout(parentWidth: Int, parentHeight: Int): Frame? {
        if (baseWidth == 0 || baseHeight == 0) return null
        val width = (baseWidth * zoom).toInt()
        val height = (baseHeight * zoom).toInt()
        val maxPanX = max(0f, (width - parentWidth) / 2f)
        val maxPanY = max(0f, (height - parentHeight) / 2f)
        panX = panX.coerceIn(-maxPanX, maxPanX)
        panY = panY.coerceIn(-maxPanY, maxPanY)
        return Frame(width, height, panX, panY)
    }

    fun zoomAround(
        factor: Float,
        focalX: Float,
        focalY: Float,
        parentWidth: Int,
        parentHeight: Int,
    ): Boolean {
        val newZoom = (zoom * factor).coerceIn(1f, 4f)
        if (newZoom == zoom) return false
        val centerX = parentWidth / 2f
        val centerY = parentHeight / 2f
        panX = focalX - centerX - (focalX - centerX - panX) * (newZoom / zoom)
        panY = focalY - centerY - (focalY - centerY - panY) * (newZoom / zoom)
        zoom = newZoom
        if (zoom <= 1.02f) {
            zoom = 1f
            panX = 0f
            panY = 0f
        }
        return true
    }

    fun panBy(dx: Float, dy: Float) {
        panX += dx
        panY += dy
    }

    data class Frame(val width: Int, val height: Int, val panX: Float, val panY: Float)
}
