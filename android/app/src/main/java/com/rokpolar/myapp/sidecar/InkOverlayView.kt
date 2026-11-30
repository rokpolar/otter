package com.rokpolar.myapp.sidecar

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.os.SystemClock
import android.util.AttributeSet
import android.view.View

/**
 * "Wet ink" overlay: draws pen strokes locally the instant the stylus touches,
 * hiding the USB round-trip latency. Strokes fade out shortly after pen-up,
 * by which time the Mac-rendered stroke has arrived in the video stream.
 *
 * Points are stored normalized (0..1) so the overlay stays aligned with the
 * video when the user pinch-zooms.
 */
class InkOverlayView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null
) : View(context, attrs) {

    private class Stroke {
        val xs = ArrayList<Float>(128)
        val ys = ArrayList<Float>(128)
        val pressures = ArrayList<Float>(128)
        var finishedAt = 0L // 0 while still being drawn
    }

    private val strokes = ArrayList<Stroke>()
    private var active: Stroke? = null

    // Predicted point (replaced every frame, never persisted)
    private var predictedValid = false
    private var predX = 0f
    private var predY = 0f
    private var predPressure = 0f

    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        color = 0xCC1A1A1A.toInt()
    }

    private val baseWidthPx = resources.displayMetrics.density * 2.2f

    fun startStroke(nx: Float, ny: Float, pressure: Float) {
        val s = Stroke()
        s.xs.add(nx); s.ys.add(ny); s.pressures.add(pressure)
        active = s
        strokes.add(s)
        predictedValid = false
        invalidate()
    }

    fun addPoint(nx: Float, ny: Float, pressure: Float) {
        val s = active ?: return
        s.xs.add(nx); s.ys.add(ny); s.pressures.add(pressure)
        predictedValid = false
        invalidate()
    }

    fun setPredictedPoint(nx: Float, ny: Float, pressure: Float) {
        if (active == null) return
        predX = nx; predY = ny; predPressure = pressure
        predictedValid = true
        invalidate()
    }

    fun endStroke() {
        active?.finishedAt = SystemClock.uptimeMillis()
        active = null
        predictedValid = false
        invalidate()
    }

    fun clearAll() {
        strokes.clear()
        active = null
        predictedValid = false
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        if (strokes.isEmpty()) return
        val w = width.toFloat()
        val h = height.toFloat()
        val now = SystemClock.uptimeMillis()
        var needsAnimation = false

        val iterator = strokes.iterator()
        while (iterator.hasNext()) {
            val s = iterator.next()
            val alpha: Int
            if (s.finishedAt == 0L) {
                alpha = 255
            } else {
                val age = now - s.finishedAt
                when {
                    age < HOLD_MS -> { alpha = 255; needsAnimation = true }
                    age < HOLD_MS + FADE_MS -> {
                        alpha = (255 * (1f - (age - HOLD_MS).toFloat() / FADE_MS)).toInt()
                        needsAnimation = true
                    }
                    else -> { iterator.remove(); continue }
                }
            }
            drawStroke(canvas, s, w, h, alpha)
        }

        // Predicted segment from the active stroke's last real point
        val a = active
        if (predictedValid && a != null && a.xs.isNotEmpty()) {
            val i = a.xs.size - 1
            drawSegment(
                canvas,
                a.xs[i] * w, a.ys[i] * h,
                predX * w, predY * h,
                (a.pressures[i] + predPressure) / 2f,
                255
            )
        }

        if (needsAnimation) postInvalidateOnAnimation()
    }

    private fun drawStroke(canvas: Canvas, s: Stroke, w: Float, h: Float, alpha: Int) {
        if (s.xs.size == 1) {
            // Dot for a tap
            paint.alpha = alpha
            paint.strokeWidth = widthFor(s.pressures[0])
            canvas.drawPoint(s.xs[0] * w, s.ys[0] * h, paint)
            return
        }
        for (i in 1 until s.xs.size) {
            drawSegment(
                canvas,
                s.xs[i - 1] * w, s.ys[i - 1] * h,
                s.xs[i] * w, s.ys[i] * h,
                (s.pressures[i - 1] + s.pressures[i]) / 2f,
                alpha
            )
        }
    }

    private fun drawSegment(canvas: Canvas, x0: Float, y0: Float, x1: Float, y1: Float, pressure: Float, alpha: Int) {
        paint.alpha = alpha
        paint.strokeWidth = widthFor(pressure)
        canvas.drawLine(x0, y0, x1, y1, paint)
    }

    private fun widthFor(pressure: Float): Float =
        baseWidthPx * (0.5f + pressure.coerceIn(0f, 1f) * 1.5f)

    private companion object {
        const val HOLD_MS = 350L
        const val FADE_MS = 250L
    }
}
