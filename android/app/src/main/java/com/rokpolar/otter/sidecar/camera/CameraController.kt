package com.rokpolar.otter.sidecar.camera

import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.input.CameraOffer
import com.rokpolar.otter.sidecar.input.UplinkWriter
import com.rokpolar.otter.sidecar.protocol.CameraControl
import com.rokpolar.otter.sidecar.protocol.CameraFacing
import com.rokpolar.otter.sidecar.protocol.CameraMessages
import com.rokpolar.otter.sidecar.protocol.CameraStopReason
import java.util.concurrent.atomic.AtomicInteger

/** The cameras of this device. */
interface CameraSource {
    fun facings(): List<CameraFacing>

    /** Returns at once; what happens next is reported to [listener] on another thread. */
    fun open(facing: CameraFacing, listener: CameraPipeline.Listener): CameraPipeline

    /** Runs [block] on the UI thread once every closed pipeline has let go of its camera. */
    fun whenReleased(block: () -> Unit)

    /** Reports PowerManager.THERMAL_STATUS_ values on the UI thread, first the current one. */
    fun watchHeat(changed: (Int) -> Unit): AutoCloseable
}

/** One camera being captured and encoded. */
interface CameraPipeline {
    fun requestIdr()

    fun capBitrate(kbps: Int)

    fun limitFps(fps: Int)

    /** No more frames are captured from here on, although the camera itself takes a moment to close. */
    fun close()

    interface Listener {
        /** Once, before the first frame. */
        fun onFormat(sps: ByteArray, pps: ByteArray, width: Int, height: Int, fps: Int)

        fun onFrame(idr: Boolean, ptsMicros: Long, nals: List<ByteArray>)

        /** The camera or the encoder can't go on. */
        fun onEnded(reason: CameraStopReason)
    }
}

data class CameraState(
    val phase: Phase = Phase.OFF,
    val facing: CameraFacing? = null,
    /** Why it is off, if not because the user or the end of the connection turned it off. */
    val problem: Problem? = null,
) {
    /** STARTING already counts as in use: the camera may be capturing. */
    enum class Phase {
        OFF,
        STARTING,
        ON,
    }

    enum class Problem {
        NO_PERMISSION,
        TAKEN,
        HOT,
        COMPUTER,
        FAILED,
    }

    val inUse: Boolean
        get() = phase != Phase.OFF
}

/**
 * Turns this tablet's camera on and off for the connected computer. It is off until [start], which
 * only the user's tap calls: nothing here remembers that it was on, and the computer can't ask for
 * it. Used on the UI thread; frames go from the encoder's thread straight to the uplink.
 */
class CameraController(
    private val source: CameraSource,
    private val runOnUi: (() -> Unit) -> Unit,
    private val changed: (CameraState) -> Unit,
) {
    var state = CameraState()
        private set

    private var stream: Stream? = null
    private var heat: AutoCloseable? = null
    private var lastId = 0

    /** Also switches: the stream that was running ends first, so the computer never mixes the two. */
    fun start(facing: CameraFacing, uplink: UplinkWriter) {
        end(CameraStopReason.USER)
        // New for every start, so the computer can tell late packets of the one before.
        lastId = (lastId + 1) and 0xFF
        val next = Stream(lastId, facing, uplink)
        stream = next
        show(CameraState(CameraState.Phase.STARTING, facing))
        next.pipeline = source.open(facing, next)
        // Reports the current state at once, so a tablet that is already hot stops here.
        val watch = source.watchHeat { if (stream === next) onHeat(it) }
        if (stream === next) heat = watch else watch.close()
    }

    /** The user, the end of the connection or leaving the app. Safe to repeat. */
    fun stop() {
        if (stream != null) end(CameraStopReason.USER)
        if (state != CameraState()) show(CameraState())
    }

    fun whenReleased(block: () -> Unit) = source.whenReleased(block)

    fun onControl(control: CameraControl) {
        val current = stream ?: return
        if (control.streamId != current.id) return
        when (control.kind) {
            CameraControl.Kind.READY ->
                show(CameraState(CameraState.Phase.ON, current.facing))
            CameraControl.Kind.FAILED -> {
                Diagnostics.warn(TAG, "The computer can't use the camera (${control.value})")
                fail(CameraStopReason.ERROR, CameraState.Problem.COMPUTER)
            }
            CameraControl.Kind.REQUEST_IDR -> current.pipeline?.requestIdr()
            CameraControl.Kind.BITRATE_CAP ->
                current.pipeline?.capBitrate(control.value.coerceIn(MIN_KBPS, MAX_KBPS).toInt())
        }
    }

    private fun onHeat(status: Int) {
        when {
            status >= SEVERE -> fail(CameraStopReason.THERMAL, CameraState.Problem.HOT)
            status >= MODERATE -> stream?.pipeline?.limitFps(WARM_FPS)
            else -> stream?.pipeline?.limitFps(FPS)
        }
    }

    private fun fail(reason: CameraStopReason, problem: CameraState.Problem) {
        end(reason)
        show(CameraState(problem = problem))
    }

    private fun end(reason: CameraStopReason) {
        val ended = stream ?: return
        stream = null
        heat?.close()
        heat = null
        // Capture first. Telling the computer only queues a packet, and may come to nothing.
        ended.end(reason)
    }

    private fun show(next: CameraState) {
        state = next
        changed(next)
    }

    private inner class Stream(
        val id: Int,
        val facing: CameraFacing,
        private val uplink: UplinkWriter,
    ) : CameraPipeline.Listener {
        @Volatile var pipeline: CameraPipeline? = null
        private var live = true
        private val sent = AtomicInteger()
        private val dropped = AtomicInteger()

        fun end(reason: CameraStopReason) {
            pipeline?.close()
            // With the lock, so START can't slip out after STOP.
            synchronized(this) {
                live = false
                uplink.stopCamera(id, CameraMessages.stop(id, reason))
            }
            Diagnostics.info(TAG, "Camera off: $reason, ${sent.get()} frames sent, ${dropped.get()} dropped")
        }

        override fun onFormat(sps: ByteArray, pps: ByteArray, width: Int, height: Int, fps: Int) {
            val body = CameraMessages.start(id, facing, fps, width, height, sps, pps)
            val open = synchronized(this) { live && uplink.startCamera(id, body) }
            if (open) Diagnostics.info(TAG, "Camera on: $facing ${width}x$height, $fps fps") else lost()
        }

        override fun onFrame(idr: Boolean, ptsMicros: Long, nals: List<ByteArray>) {
            when (uplink.sendCameraFrame(id, idr, CameraMessages.frame(id, idr, ptsMicros, nals))) {
                CameraOffer.QUEUED -> sent.incrementAndGet()
                CameraOffer.DROPPED -> dropped.incrementAndGet()
                CameraOffer.NEEDS_IDR -> {
                    dropped.incrementAndGet()
                    pipeline?.requestIdr()
                }
                CameraOffer.CLOSED -> lost()
            }
        }

        override fun onEnded(reason: CameraStopReason) = runOnUi {
            if (stream === this) {
                fail(
                    reason,
                    when (reason) {
                        CameraStopReason.PERMISSION -> CameraState.Problem.NO_PERMISSION
                        CameraStopReason.PREEMPTED -> CameraState.Problem.TAKEN
                        else -> CameraState.Problem.FAILED
                    },
                )
            }
        }

        /** The connection ended without the UI hearing of it yet: don't keep capturing for nobody. */
        private fun lost() = runOnUi { if (stream === this) stop() }
    }

    companion object {
        const val WIDTH = 1280
        const val HEIGHT = 720
        const val FPS = 30
        const val WARM_FPS = 15
        const val KBPS = 3000
        private const val MIN_KBPS = 300L
        private const val MAX_KBPS = KBPS.toLong()
        /** PowerManager.THERMAL_STATUS_MODERATE and _SEVERE. */
        private const val MODERATE = 2
        private const val SEVERE = 3
        private const val TAG = "Otter.Camera"
    }
}
