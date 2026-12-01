package com.rokpolar.otter.sidecar

import android.annotation.SuppressLint
import android.content.Context
import android.os.SystemClock
import android.view.HapticFeedbackConstants
import android.view.Gravity
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.SurfaceView
import android.view.View
import android.view.ViewConfiguration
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
    private val viewConfig = ViewConfiguration.get(context)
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
                    touchSender()?.sendGesture(GestureKind.SECONDARY_CLICK, GesturePhase.BEGAN, nx, ny, 0f, 0f)
                }

                override fun scroll(phase: Int, x: Float, y: Float, dx: Float, dy: Float) {
                    val (nx, ny) = normalized(x, y) ?: return
                    touchSender()?.sendGesture(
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
                if (fingers.momentumFrame(SystemClock.uptimeMillis())) surfaceView.postOnAnimation(this)
            }
        }
    private var fingerGestures = false
    private val penTap = PenTapFilter(viewConfig.scaledTouchSlop / 2f)
    private val heldPen = ArrayList<FloatArray>()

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
        endFingerGesture()
        heldPen.clear()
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
            endFingerGesture()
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
                penTap.down(event.getX(index), event.getY(index), event.eventTime)
                heldPen.clear()
                sender.send(TouchAction.DOWN, tool, x, y, pressure, tiltX, tiltY)
                if (ink) inkOverlay.startStroke(x, y, pressure)
            }
            TouchAction.MOVE -> {
                for (i in 0 until event.historySize) {
                    val hx = event.getHistoricalX(index, i)
                    val hy = event.getHistoricalY(index, i)
                    val hp = event.getHistoricalPressure(index, i)
                    sendPenMove(sender, tool, hx, hy, width, height, hp, tiltX, tiltY, event.getHistoricalEventTime(i))
                    if (ink) inkOverlay.addPoint(hx / width, hy / height, hp)
                }
                sendPenMove(sender, tool, event.getX(index), event.getY(index), width, height, pressure, tiltX, tiltY, event.eventTime)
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
                if (penTap.isTap(event.eventTime)) heldPen.clear() else flushPen(sender, tool)
                sender.send(TouchAction.UP, tool, x, y, 0f)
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
        val sample = floatArrayOf(px / width, py / height, pressure, tiltX, tiltY)
        if (penTap.hold(px, py, time)) {
            heldPen.add(sample)
            return
        }
        flushPen(sender, tool)
        sender.send(TouchAction.MOVE, tool, sample[0], sample[1], sample[2], sample[3], sample[4])
    }

    private fun flushPen(sender: TouchSender, tool: Int) {
        for (s in heldPen) sender.send(TouchAction.MOVE, tool, s[0], s[1], s[2], s[3], s[4])
        heldPen.clear()
    }

    private fun normalized(x: Float, y: Float): Pair<Float, Float>? {
        val width = surfaceView.width.toFloat()
        val height = surfaceView.height.toFloat()
        if (width <= 0 || height <= 0) return null
        return (x / width) to (y / height)
    }

    private fun endFingerGesture() {
        surfaceView.removeCallbacks(holdTimer)
        surfaceView.removeCallbacks(glide)
        fingers.cancel()
    }

    private fun handleFinger(view: View, event: MotionEvent): Boolean {
        val mode = settings.touchMode
        val sender = touchSender()
        val forwardsFinger = mode == AppSettings.TOUCH_ALL && sender != null

        val focal = rawFocal(event)
        focalRawX = focal.first
        focalRawY = focal.second
        scaleDetector.onTouchEvent(event)

        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                gestureActive = false
                lastFocalX = focal.first
                lastFocalY = focal.second
                endFingerGesture()
                // Hosts that understand GESTURE get tablet-style touch; older hosts get a mouse.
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
                // Two fingers zoom and pan the tablet view.
                endFingerGesture()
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
                } else if (viewport.zoom > 1f && (gestureActive || !forwardsFinger)) {
                    viewport.panBy(focal.first - lastFocalX, focal.second - lastFocalY)
                    applyLayout()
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
