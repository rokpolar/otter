package com.rokpolar.myapp.sidecar

import android.annotation.SuppressLint
import android.content.Context
import android.view.Gravity
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.SurfaceView
import android.view.View
import android.widget.FrameLayout
import androidx.input.motionprediction.MotionEventPredictor
import kotlin.math.cos
import kotlin.math.sin

/** Maps stylus, finger, and pinch gestures onto one video surface. */
class SurfaceInput(
    context: Context,
    private val surfaceView: SurfaceView,
    private val inkOverlay: InkOverlayView,
    private val settings: AppSettings,
    private val touchSender: () -> TouchSender?,
) {
    private val viewport = VideoViewport()
    private var videoWidth = 0
    private var videoHeight = 0
    private val motionPredictor = MotionEventPredictor.newInstance(surfaceView)
    private val scaleDetector =
        ScaleGestureDetector(
                context,
                object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
                    override fun onScale(detector: ScaleGestureDetector): Boolean {
                        applyZoom(detector.scaleFactor, focalRawX, focalRawY)
                        return true
                    }
                },
            )
            .apply { isQuickScaleEnabled = false }

    private val stroke = StylusStroke()
    private var lastPenX = 0f
    private var lastPenY = 0f
    private var lastPenTool = TouchTool.STYLUS
    private var predictStroke = false
    private var gestureActive = false
    private var fingerMouseDown = false
    private var lastFocalX = 0f
    private var lastFocalY = 0f
    private var focalRawX = 0f
    private var focalRawY = 0f

    init {
        attach()
        (surfaceView.parent as View).addOnLayoutChangeListener { _, left, top, right, bottom, oldLeft,
            oldTop, oldRight, oldBottom ->
            if (right - left != oldRight - oldLeft || bottom - top != oldBottom - oldTop) {
                fitVideo()
            }
        }
    }

    fun onWaiting() {
        videoWidth = 0
        videoHeight = 0
        stroke.reset()
        fingerMouseDown = false
        gestureActive = false
        inkOverlay.clearAll()
    }

    fun applyAspectRatio(videoW: Int, videoH: Int) {
        videoWidth = videoW
        videoHeight = videoH
        fitVideo()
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

    private fun applyZoom(factor: Float, fx: Float, fy: Float) {
        val parent = surfaceView.parent as? View ?: return
        if (!viewport.zoomAround(factor, fx, fy, parent.width, parent.height)) return
        applyLayout()
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun attach() {
        surfaceView.setOnTouchListener { view, event -> forwardTouch(view, event) }
        surfaceView.setOnHoverListener { view, event ->
            if (event.actionMasked == MotionEvent.ACTION_HOVER_MOVE) {
                forwardPoint(view, event, TouchAction.HOVER)
            } else {
                false
            }
        }
    }

    private fun forwardTouch(view: View, event: MotionEvent): Boolean {
        val changed = event.actionIndex
        val action = event.actionMasked
        val previousId = stroke.pointerId
        val penAction = stroke.update(action, event.getPointerId(changed), event.getToolType(changed))
        if (event.pointerCount > 1) predictStroke = false
        if (penAction == null) return stroke.ownsGesture || handleFinger(view, event)
        if (penAction == TouchAction.DOWN) {
            predictStroke = action == MotionEvent.ACTION_DOWN
            if (fingerMouseDown) {
                forwardFingerMouse(view, event, TouchAction.UP)
                fingerMouseDown = false
            }
        }
        val id = if (penAction == TouchAction.UP) previousId else stroke.pointerId
        val index = event.findPointerIndex(id)
        if (index < 0) {
            // Android may synthesize CANCEL without the original pointer data.
            if (penAction == TouchAction.UP && settings.touchMode != AppSettings.TOUCH_OFF) {
                touchSender()?.send(TouchAction.UP, lastPenTool, lastPenX, lastPenY, 0f)
                inkOverlay.endStroke()
            }
            return true
        }
        return handleStylus(view, event, index, penAction)
    }

    private fun handleStylus(view: View, event: MotionEvent, index: Int, action: Int): Boolean {
        val sender = touchSender() ?: return false
        val mode = settings.touchMode
        if (mode == AppSettings.TOUCH_OFF) return false

        val width = view.width.toFloat()
        val height = view.height.toFloat()
        if (width <= 0 || height <= 0) return false

        val isEraser = event.getToolType(index) == MotionEvent.TOOL_TYPE_ERASER
        val tool = if (isEraser) TouchTool.ERASER else TouchTool.STYLUS
        val ink = settings.inkPreview && !isEraser
        val (tiltX, tiltY) = tiltOf(event, index)
        val x = event.getX(index) / width
        val y = event.getY(index) / height
        lastPenX = x
        lastPenY = y
        lastPenTool = tool
        val pressure = event.getPressure(index)
        if (predictStroke) motionPredictor.record(event)

        when (action) {
            TouchAction.DOWN -> {
                sender.send(TouchAction.DOWN, tool, x, y, pressure, tiltX, tiltY)
                if (ink) inkOverlay.startStroke(x, y, pressure)
            }
            TouchAction.MOVE -> {
                for (i in 0 until event.historySize) {
                    val hx = event.getHistoricalX(index, i) / width
                    val hy = event.getHistoricalY(index, i) / height
                    val hp = event.getHistoricalPressure(index, i)
                    sender.send(TouchAction.MOVE, tool, hx, hy, hp, tiltX, tiltY)
                    if (ink) inkOverlay.addPoint(hx, hy, hp)
                }
                sender.send(TouchAction.MOVE, tool, x, y, pressure, tiltX, tiltY)
                if (ink) {
                    inkOverlay.addPoint(x, y, pressure)
                    if (predictStroke) motionPredictor.predict()?.let { predicted ->
                        inkOverlay.setPredictedPoint(
                            predicted.x / width, predicted.y / height, predicted.pressure,
                        )
                        predicted.recycle()
                    }
                }
            }
            TouchAction.UP -> {
                sender.send(TouchAction.UP, tool, x, y, 0f)
                inkOverlay.endStroke()
            }
        }
        return true
    }

    private fun handleFinger(view: View, event: MotionEvent): Boolean {
        val mode = settings.touchMode
        val forwardsFinger = mode == AppSettings.TOUCH_ALL && touchSender() != null

        val focal = rawFocal(event)
        focalRawX = focal.first
        focalRawY = focal.second
        scaleDetector.onTouchEvent(event)

        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                gestureActive = false
                lastFocalX = focal.first
                lastFocalY = focal.second
                if (forwardsFinger) {
                    forwardFingerMouse(view, event, TouchAction.DOWN)
                    fingerMouseDown = true
                }
            }
            MotionEvent.ACTION_POINTER_DOWN -> {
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
                } else if (viewport.zoom > 1f && (gestureActive || !forwardsFinger)) {
                    viewport.panBy(focal.first - lastFocalX, focal.second - lastFocalY)
                    applyLayout()
                }
                lastFocalX = focal.first
                lastFocalY = focal.second
            }
            MotionEvent.ACTION_UP,
            MotionEvent.ACTION_CANCEL -> {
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

    private fun rawFocal(event: MotionEvent): Pair<Float, Float> {
        var sx = 0f
        var sy = 0f
        var n = 0
        val skip =
            if (event.actionMasked == MotionEvent.ACTION_POINTER_UP) event.actionIndex else -1
        for (i in 0 until event.pointerCount) {
            if (i == skip) continue
            sx += event.getRawX(i)
            sy += event.getRawY(i)
            n++
        }
        return if (n == 0) 0f to 0f else (sx / n) to (sy / n)
    }

    private fun tiltOf(event: MotionEvent, index: Int): Pair<Float, Float> {
        val tilt = event.getAxisValue(MotionEvent.AXIS_TILT, index)
        if (tilt == 0f) return 0f to 0f
        val orientation = event.getAxisValue(MotionEvent.AXIS_ORIENTATION, index)
        val s = sin(tilt)
        return (s * sin(orientation)) to (-s * cos(orientation))
    }

    private fun forwardPoint(view: View, event: MotionEvent, action: Int): Boolean {
        val sender = touchSender() ?: return false
        if (settings.touchMode == AppSettings.TOUCH_OFF) return false
        val width = view.width.toFloat()
        val height = view.height.toFloat()
        if (width <= 0 || height <= 0) return false
        val tool = when (event.getToolType(0)) {
            MotionEvent.TOOL_TYPE_STYLUS -> TouchTool.STYLUS
            MotionEvent.TOOL_TYPE_ERASER -> TouchTool.ERASER
            else -> if (settings.touchMode == AppSettings.TOUCH_ALL) TouchTool.FINGER else return false
        }
        sender.send(
            action,
            tool,
            event.x / width,
            event.y / height,
            0f,
        )
        return true
    }
}
