package com.rokpolar.otter.sidecar.ui

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Typeface
import android.os.SystemClock
import android.util.AttributeSet
import android.view.View
import android.view.animation.DecelerateInterpolator
import com.rokpolar.otter.sidecar.R

/**
 * The picture the computer apps show too: the computer and this tablet. The nearer they are, the
 * closer the connection; a dashed computer isn't there yet. The title says the same in words, so
 * screen readers skip it. Sizes are in the units of the computer apps' picture.
 */
class DeskView @JvmOverloads constructor(context: Context, attrs: AttributeSet? = null) : View(context, attrs) {
    private val density = resources.displayMetrics.density
    private val foam = context.getColor(R.color.foam)
    private val onFoam = context.getColor(R.color.on_foam)
    private val kelp = context.getColor(R.color.kelp)
    private val onKelp = context.getColor(R.color.on_kelp)
    private val line = context.getColor(R.color.on_tablet)
    private val urchin = context.getColor(R.color.urchin)
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val stroke = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val label =
        Paint(Paint.ANTI_ALIAS_FLAG).apply {
            textAlign = Paint.Align.CENTER
            textSize = 15f
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        }
    private val missing = DashPathEffect(floatArrayOf(6f, 6f), 0f)
    private val stand =
        Path().apply {
            moveTo(-17f, 66f)
            lineTo(17f, 66f)
            lineTo(22f, 91f)
            lineTo(-22f, 91f)
            close()
        }
    private val pen =
        Path().apply {
            moveTo(-30f, 22f)
            for ((width, peak) in listOf(13f to -7f, 12f to 6f, 10f to -5f, 12f to 5f, 14f to -4f)) {
                rQuadTo(width / 2, peak, width, 0f)
            }
        }

    private var desk = TabletState().desk
    private var gap = desk.gap
    private var move: ValueAnimator? = null

    fun show(next: Desk) {
        if (next == desk) return
        val from = gap
        desk = next
        move?.cancel()
        move = null
        if (isShown && ValueAnimator.areAnimatorsEnabled()) {
            move =
                ValueAnimator.ofFloat(from, next.gap).apply {
                    duration = 420
                    interpolator = DecelerateInterpolator(2f)
                    addUpdateListener {
                        gap = it.animatedValue as Float
                        invalidate()
                    }
                    start()
                }
        } else {
            gap = next.gap
        }
        invalidate()
    }

    override fun onDetachedFromWindow() {
        move?.end()
        super.onDetachedFromWindow()
    }

    override fun onDraw(canvas: Canvas) {
        val scale = minOf(width / WIDTH, height / HEIGHT, MAX_SCALE * density)
        // The keyboard or a small window leaves no room for a picture worth looking at.
        if (scale < MIN_SCALE * density) return
        canvas.save()
        canvas.translate(width / 2f, height / 2f)
        canvas.scale(scale, scale)
        val span = COMPUTER_WIDTH + gap + TABLET_WIDTH
        val computer = (COMPUTER_WIDTH - span) / 2
        val tablet = (span - TABLET_WIDTH) / 2
        canvas.translate(0f, -15f)
        drawComputer(canvas, computer)
        val from = computer + COMPUTER_WIDTH / 2 + 10
        val to = tablet - TABLET_WIDTH / 2 - 10
        when (desk.link) {
            Desk.Link.NONE -> Unit
            Desk.Link.CUT -> drawCut(canvas, (from + to) / 2)
            Desk.Link.DOTS -> drawRope(canvas, from, to, 5f, floatArrayOf(0.1f, 9f))
            Desk.Link.DASHES -> drawRope(canvas, from, to, 3f, floatArrayOf(7f, 8f))
        }
        drawTablet(canvas, tablet)
        canvas.restore()
    }

    private fun drawComputer(canvas: Canvas, x: Float) {
        canvas.save()
        canvas.translate(x, 0f)
        outline(2f)
        val halfWidth = COMPUTER_WIDTH / 2
        if (desk.computerHere) {
            fill.color = line
            canvas.drawPath(stand, fill)
            canvas.drawRoundRect(-46f, 90f, 46f, 98f, 4f, 4f, fill)
            fill.color = foam
            canvas.drawRoundRect(-halfWidth, -68f, halfWidth, 68f, 6f, 6f, fill)
            fill.color = onFoam
            fill.alpha = 51
            canvas.drawRoundRect(-44f, 47f, 44f, 60f, 4f, 4f, fill)
        } else {
            stroke.pathEffect = missing
            canvas.drawLine(-46f, 94f, 46f, 94f, stroke)
        }
        canvas.drawRoundRect(-halfWidth, -68f, halfWidth, 68f, 6f, 6f, stroke)
        drawLabel(canvas, R.string.desk_computer, if (desk.computerHere) onFoam else line, 5f)
        canvas.restore()
    }

    private fun drawTablet(canvas: Canvas, x: Float) {
        canvas.save()
        canvas.translate(x, TABLET_DROP)
        val halfWidth = TABLET_WIDTH / 2
        fill.color = kelp
        canvas.drawRoundRect(-halfWidth, -42f, halfWidth, 42f, 6f, 6f, fill)
        outline(2f)
        canvas.drawRoundRect(-halfWidth, -42f, halfWidth, 42f, 6f, 6f, stroke)
        drawLabel(canvas, R.string.desk_tablet, onKelp, 2f)
        stroke.color = onKelp
        canvas.drawPath(pen, stroke)
        canvas.restore()
    }

    private fun drawLabel(canvas: Canvas, text: Int, color: Int, baseline: Float) {
        label.color = color
        canvas.drawText(context.getString(text), 0f, baseline, label)
    }

    /** Dots over Wi-Fi, dashes over a cable. It flows while the connection is being made. */
    private fun drawRope(canvas: Canvas, from: Float, to: Float, width: Float, dash: FloatArray) {
        outline(width)
        val flows = desk.flows && ValueAnimator.areAnimatorsEnabled()
        val phase = if (flows) SystemClock.uptimeMillis() % 700 / 700f * dash.sum() else 0f
        stroke.pathEffect = DashPathEffect(dash, phase)
        canvas.drawLine(from, TABLET_DROP, to, TABLET_DROP, stroke)
        if (flows) postInvalidateOnAnimation()
    }

    private fun drawCut(canvas: Canvas, x: Float) {
        outline(4f)
        stroke.color = urchin
        canvas.drawLine(x - 8, TABLET_DROP - 8, x + 8, TABLET_DROP + 8, stroke)
        canvas.drawLine(x - 8, TABLET_DROP + 8, x + 8, TABLET_DROP - 8, stroke)
    }

    private fun outline(width: Float) {
        stroke.color = line
        stroke.strokeWidth = width
        stroke.strokeCap = Paint.Cap.ROUND
        stroke.pathEffect = null
    }

    private companion object {
        const val COMPUTER_WIDTH = 216f
        const val TABLET_WIDTH = 132f
        const val TABLET_DROP = 22f
        /** The picture at its widest, with room for the lines' thickness. */
        const val WIDTH = 424f
        const val HEIGHT = 172f
        const val MAX_SCALE = 1.7f
        const val MIN_SCALE = 0.6f
    }
}
