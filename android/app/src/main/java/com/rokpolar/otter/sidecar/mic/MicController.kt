package com.rokpolar.otter.sidecar.mic

import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.input.MicOffer
import com.rokpolar.otter.sidecar.input.UplinkWriter
import com.rokpolar.otter.sidecar.protocol.MicControl
import com.rokpolar.otter.sidecar.protocol.MicMessages
import com.rokpolar.otter.sidecar.protocol.MicStopReason
import java.util.concurrent.atomic.AtomicInteger

/** The microphone of this device. */
interface MicSource {
    val available: Boolean

    /** Returns at once; what happens next is reported to [listener] on another thread. */
    fun open(listener: MicCapture.Listener): MicCapture
}

/** The microphone being recorded. */
interface MicCapture {
    /** Doesn't wait. Recording stops here, or right after it has started if it is only starting. */
    fun close()

    interface Listener {
        /** Once, before the first sound. */
        fun onStarted()

        /** [MicController.FRAME_SAMPLES] samples. The caller uses [pcm] again afterwards. */
        fun onSound(ptsMicros: Long, pcm: ByteArray)

        /** Recording can't go on. */
        fun onEnded(reason: MicStopReason)
    }
}

data class MicState(
    val phase: Phase = Phase.OFF,
    /** Why it is off, if not because the user or the end of the connection turned it off. */
    val problem: Problem? = null,
) {
    /** STARTING already counts as in use: the microphone may be recording. */
    enum class Phase {
        OFF,
        STARTING,
        ON,
    }

    enum class Problem {
        NO_PERMISSION,
        TAKEN,
        COMPUTER,
        FAILED,
    }

    val inUse: Boolean
        get() = phase != Phase.OFF
}

/**
 * Turns this tablet's microphone on and off for the connected computer. It is off until [start],
 * which only the user's tap calls: nothing here remembers that it was on, and the computer can't ask
 * for it. Used on the UI thread; sound goes from the recording thread straight to the uplink.
 */
class MicController(
    private val source: MicSource,
    private val runOnUi: (() -> Unit) -> Unit,
    private val changed: (MicState) -> Unit,
) {
    var state = MicState()
        private set

    private var stream: Stream? = null
    private var lastId = 0

    fun start(uplink: UplinkWriter) {
        end(MicStopReason.USER)
        // New for every start, so the computer can tell late packets of the one before.
        lastId = (lastId + 1) and 0xFF
        val next = Stream(lastId, uplink)
        stream = next
        show(MicState(MicState.Phase.STARTING))
        next.capture = source.open(next)
    }

    /** The user, the end of the connection or leaving the app. Safe to repeat. */
    fun stop() {
        if (stream != null) end(MicStopReason.USER)
        if (state != MicState()) show(MicState())
    }

    fun onControl(control: MicControl) {
        val current = stream ?: return
        if (control.streamId != current.id) return
        when (control.kind) {
            MicControl.Kind.READY -> show(MicState(MicState.Phase.ON))
            MicControl.Kind.FAILED -> {
                Diagnostics.warn(TAG, "The computer can't use the microphone (${control.value})")
                fail(MicStopReason.ERROR, MicState.Problem.COMPUTER)
            }
        }
    }

    private fun fail(reason: MicStopReason, problem: MicState.Problem) {
        end(reason)
        show(MicState(problem = problem))
    }

    private fun end(reason: MicStopReason) {
        val ended = stream ?: return
        stream = null
        // Recording first. Telling the computer only queues a packet, and may come to nothing.
        ended.end(reason)
    }

    private fun show(next: MicState) {
        state = next
        changed(next)
    }

    private inner class Stream(val id: Int, private val uplink: UplinkWriter) : MicCapture.Listener {
        @Volatile var capture: MicCapture? = null
        private var live = true
        private val sent = AtomicInteger()
        private val dropped = AtomicInteger()

        fun end(reason: MicStopReason) {
            capture?.close()
            // With the lock, so START can't slip out after STOP.
            synchronized(this) {
                live = false
                uplink.stopMic(id, MicMessages.stop(id, reason))
            }
            // Counts only: nothing about what was heard, not even how loud it was.
            Diagnostics.info(TAG, "Microphone off: $reason, ${sent.get()} packets sent, ${dropped.get()} dropped")
        }

        override fun onStarted() {
            val body = MicMessages.start(id, CHANNELS, SAMPLE_RATE, FRAME_SAMPLES)
            val open = synchronized(this) { live && uplink.startMic(id, body) }
            if (open) Diagnostics.info(TAG, "Microphone on: $SAMPLE_RATE Hz") else lost()
        }

        override fun onSound(ptsMicros: Long, pcm: ByteArray) {
            when (uplink.sendMicData(id, MicMessages.data(id, ptsMicros, pcm))) {
                MicOffer.QUEUED -> sent.incrementAndGet()
                MicOffer.DROPPED_OLDEST -> dropped.incrementAndGet()
                MicOffer.CLOSED -> lost()
            }
        }

        override fun onEnded(reason: MicStopReason) = runOnUi {
            if (stream === this) {
                fail(
                    reason,
                    when (reason) {
                        MicStopReason.PERMISSION -> MicState.Problem.NO_PERMISSION
                        MicStopReason.PREEMPTED -> MicState.Problem.TAKEN
                        else -> MicState.Problem.FAILED
                    },
                )
            }
        }

        /** The connection ended without the UI hearing of it yet: don't keep recording for nobody. */
        private fun lost() = runOnUi { if (stream === this) stop() }
    }

    companion object {
        const val SAMPLE_RATE = 48_000
        const val CHANNELS = 1
        /** 20 ms. */
        const val FRAME_SAMPLES = 960
        const val FRAME_BYTES = FRAME_SAMPLES * CHANNELS * 2
        private const val TAG = "Otter.Mic"
    }
}
