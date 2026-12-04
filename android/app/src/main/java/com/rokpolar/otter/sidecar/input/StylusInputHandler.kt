package com.rokpolar.otter.sidecar.input

import android.view.MotionEvent
import android.view.SurfaceView
import android.view.View
import androidx.input.motionprediction.MotionEventPredictor
import com.rokpolar.otter.sidecar.protocol.GestureKind
import com.rokpolar.otter.sidecar.protocol.GesturePhase
import com.rokpolar.otter.sidecar.protocol.TouchAction
import com.rokpolar.otter.sidecar.protocol.TouchTool
import com.rokpolar.otter.sidecar.settings.AppSettings
import com.rokpolar.otter.sidecar.settings.TouchMode
import com.rokpolar.otter.sidecar.ui.InkOverlayView
import kotlin.math.cos
import kotlin.math.sin

/**
 * Handles stylus and eraser touch streams: palm-safe pointer ownership, tap wobble filtering,
 * motion prediction, tilt decomposition, and local wet-ink preview.
 */
internal class StylusInputHandler(
    surfaceView: SurfaceView,
    private val inkOverlay: InkOverlayView,
    private val settings: AppSettings,
    touchSlop: Float,
    private val touchSender: () -> TouchSender?,
    private val onStylusDown: (View, MotionEvent) -> Unit,
) {
    private val stroke = StylusStroke()
    private val motionPredictor = MotionEventPredictor.newInstance(surfaceView)
    private val penTap = PenTapFilter(touchSlop / 2f)
    private val heldSamples = ArrayList<PenSample>()

    private var lastPenX = 0f
    private var lastPenY = 0f
    private var lastPenTool = TouchTool.STYLUS
    private var predictStroke = false
    // This stroke started with the pen's side button held: it was sent as one right-click.
    private var buttonStroke = false

    val ownsCurrentGesture: Boolean
        get() = stroke.ownsGesture

    fun reset() {
        stroke.reset()
        heldSamples.clear()
        buttonStroke = false
    }

    /** Returns null when the event does not belong to a stylus stroke. */
    fun onTouch(view: View, event: MotionEvent): Boolean? {
        val changed = event.actionIndex
        val action = event.actionMasked
        val previousId = stroke.pointerId
        val penAction =
            stroke.update(action, event.getPointerId(changed), event.getToolType(changed))
        if (event.pointerCount > 1) predictStroke = false
        if (penAction == null) return if (stroke.ownsGesture) true else null

        if (penAction == TouchAction.DOWN) {
            predictStroke = action == MotionEvent.ACTION_DOWN
            onStylusDown(view, event)
        }
        val id = if (penAction == TouchAction.UP) previousId else stroke.pointerId
        val index = event.findPointerIndex(id)
        if (index < 0) {
            // Android may synthesize CANCEL without the original pointer data.
            if (penAction == TouchAction.UP && !buttonStroke && settings.touchMode != TouchMode.OFF) {
                touchSender()?.send(TouchAction.UP, lastPenTool, lastPenX, lastPenY, 0f)
                inkOverlay.endStroke()
            }
            return true
        }
        return handleSample(view, event, index, penAction)
    }

    private fun handleSample(view: View, event: MotionEvent, index: Int, action: Int): Boolean {
        val sender = touchSender() ?: return false
        if (settings.touchMode == TouchMode.OFF) return false

        val width = view.width.toFloat()
        val height = view.height.toFloat()
        if (width <= 0 || height <= 0) return false

        val isEraser = event.getToolType(index) == MotionEvent.TOOL_TYPE_ERASER
        val tool = if (isEraser) TouchTool.ERASER else TouchTool.STYLUS
        val ink = settings.inkPreview && !isEraser
        val (tiltX, tiltY) = tiltOf(event, index)
        val nx = event.getX(index) / width
        val ny = event.getY(index) / height
        lastPenX = nx
        lastPenY = ny
        lastPenTool = tool
        val pressure = event.getPressure(index)
        if (predictStroke) motionPredictor.record(event)

        if (action == TouchAction.DOWN) {
            buttonStroke =
                isPenSecondaryClick(event.buttonState, event.getToolType(index), sender.hostGestures)
            if (buttonStroke) {
                sender.sendGesture(GestureKind.SECONDARY_CLICK, GesturePhase.BEGAN, nx, ny, 0f, 0f)
            }
        }
        // The rest of a side-button stroke is the same right-click: no ink, no drag.
        if (buttonStroke) return true

        when (action) {
            TouchAction.DOWN -> {
                penTap.down(event.getX(index), event.getY(index), event.eventTime)
                heldSamples.clear()
                sender.send(TouchAction.DOWN, tool, nx, ny, pressure, tiltX, tiltY)
                if (ink) inkOverlay.startStroke(nx, ny, pressure)
            }
            TouchAction.MOVE -> {
                for (i in 0 until event.historySize) {
                    val hx = event.getHistoricalX(index, i)
                    val hy = event.getHistoricalY(index, i)
                    val hp = event.getHistoricalPressure(index, i)
                    sendPenMove(
                        sender,
                        tool,
                        hx,
                        hy,
                        width,
                        height,
                        hp,
                        tiltX,
                        tiltY,
                        event.getHistoricalEventTime(i),
                    )
                    if (ink) inkOverlay.addPoint(hx / width, hy / height, hp)
                }
                sendPenMove(
                    sender,
                    tool,
                    event.getX(index),
                    event.getY(index),
                    width,
                    height,
                    pressure,
                    tiltX,
                    tiltY,
                    event.eventTime,
                )
                if (ink) {
                    inkOverlay.addPoint(nx, ny, pressure)
                    if (predictStroke) {
                        motionPredictor.predict()?.let { predicted ->
                            inkOverlay.setPredictedPoint(
                                predicted.x / width,
                                predicted.y / height,
                                predicted.pressure,
                            )
                            predicted.recycle()
                        }
                    }
                }
            }
            TouchAction.UP -> {
                if (penTap.isTap(event.eventTime)) heldSamples.clear() else flushHeld(sender, tool)
                sender.send(TouchAction.UP, tool, nx, ny, 0f)
                inkOverlay.endStroke()
            }
        }
        return true
    }

    private fun sendPenMove(
        sender: TouchSender,
        tool: Int,
        px: Float,
        py: Float,
        width: Float,
        height: Float,
        pressure: Float,
        tiltX: Float,
        tiltY: Float,
        time: Long,
    ) {
        val sample = PenSample(px / width, py / height, pressure, tiltX, tiltY)
        if (penTap.hold(px, py, time)) {
            heldSamples.add(sample)
            return
        }
        flushHeld(sender, tool)
        sender.send(
            TouchAction.MOVE,
            tool,
            sample.nx,
            sample.ny,
            sample.pressure,
            sample.tiltX,
            sample.tiltY,
        )
    }

    private fun flushHeld(sender: TouchSender, tool: Int) {
        for (sample in heldSamples) {
            sender.send(
                TouchAction.MOVE,
                tool,
                sample.nx,
                sample.ny,
                sample.pressure,
                sample.tiltX,
                sample.tiltY,
            )
        }
        heldSamples.clear()
    }

    private fun tiltOf(event: MotionEvent, index: Int): Pair<Float, Float> {
        val tilt = event.getAxisValue(MotionEvent.AXIS_TILT, index)
        if (tilt == 0f) return 0f to 0f
        val orientation = event.getAxisValue(MotionEvent.AXIS_ORIENTATION, index)
        val s = sin(tilt)
        return (s * sin(orientation)) to (-s * cos(orientation))
    }
}

/**
 * A pen that touches down with its side button held right-clicks, as a Wacom or S Pen barrel
 * button does. It needs a host that takes GESTURE packets; older hosts get the plain pen stroke.
 * Android reports the button as BUTTON_STYLUS_PRIMARY, and some pens as BUTTON_SECONDARY.
 */
internal fun isPenSecondaryClick(buttonState: Int, toolType: Int, hostGestures: Boolean): Boolean =
    hostGestures &&
        toolType == MotionEvent.TOOL_TYPE_STYLUS &&
        (buttonState and (MotionEvent.BUTTON_STYLUS_PRIMARY or MotionEvent.BUTTON_SECONDARY)) != 0
