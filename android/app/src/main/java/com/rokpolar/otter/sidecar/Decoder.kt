package com.rokpolar.otter.sidecar

import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaCodecList
import android.media.MediaFormat
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.Surface
import java.nio.ByteBuffer
import java.util.concurrent.atomic.AtomicBoolean

class VideoDecoder(
    private val surface: Surface,
    private val onOutputFailure: () -> Unit,
    private val onFirstFrameRendered: (VideoDecoder) -> Unit,
) {
    private var codec: MediaCodec? = null
    /** Presentation time -> System.nanoTime() when the frame went into the decoder. */
    private val queued = java.util.concurrent.ConcurrentHashMap<Long, Long>()
    private var configured = false
    private var outputRunning = AtomicBoolean(false)
    private var outputThread: Thread? = null

    @Synchronized
    fun configure(sps: ByteArray, pps: ByteArray, width: Int, height: Int) {
        release()
        val format =
            MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, width, height).apply {
                // MediaCodec requires Annex-B start codes for H.264 codec-specific data.
                // CONFIG carries the raw VideoToolbox parameter-set NALs.
                setByteBuffer("csd-0", ByteBuffer.wrap(START_CODE + sps))
                setByteBuffer("csd-1", ByteBuffer.wrap(START_CODE + pps))
                // Realtime priority hint for the codec scheduler
                setInteger(MediaFormat.KEY_PRIORITY, 0)
            }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            format.setInteger(MediaFormat.KEY_LOW_LATENCY, 1)
        }
        // Qualcomm: output each frame as soon as it is decoded instead of holding it for
        // picture reordering. The host never reorders (no B-frames). Other vendors ignore these.
        format.setInteger("vendor.qti-ext-dec-picture-order.enable", 1)
        format.setInteger("vendor.qti-ext-dec-low-latency.enable", 1)
        val decoder = startedDecoder(format, surface)
        codec = decoder
        val active = AtomicBoolean(true)
        val firstFrame = AtomicBoolean(true)
        decoder.setOnFrameRenderedListener(
            { _, _, _ ->
                if (active.get() && firstFrame.compareAndSet(true, false)) {
                    Diagnostics.info(TAG, "First video frame rendered")
                    onFirstFrameRendered(this)
                }

            },
            Handler(Looper.getMainLooper()),
        )
        configured = true
        outputRunning = active
        // Drain independently of incoming frames: a static desktop may send just one.
        outputThread =
            Thread({ drainOutput(decoder, active) }, "SubMonitorVideoOutput").also { it.start() }
        Diagnostics.info(TAG, "Decoder configured ${width}x$height")
    }

    /**
     * The hardware decoder that advertises low latency, when the tablet has one. Some vendors
     * ship it as a separate component (Qualcomm `c2.qti.avc.decoder.low_latency`) and the
     * default component ignores KEY_LOW_LATENCY. On TB710FU it cut decode time from about
     * 41 ms to about 16 ms (docs/BENCHMARKS.md). A candidate counts only once it is created,
     * configured and started; any failure releases it and tries the next, then the default.
     * Returned started; the frame-rendered listener is attached by the caller before frames.
     */
    private fun startedDecoder(format: MediaFormat, surface: Surface): MediaCodec {
        val mime = MediaFormat.MIMETYPE_VIDEO_AVC
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val candidates =
                MediaCodecList(MediaCodecList.REGULAR_CODECS).codecInfos.filter { info ->
                    !info.isEncoder &&
                        info.isHardwareAccelerated &&
                        info.supportedTypes.any { it.equals(mime, ignoreCase = true) } &&
                        info.getCapabilitiesForType(mime)
                            .isFeatureSupported(MediaCodecInfo.CodecCapabilities.FEATURE_LowLatency)
                }
            for (info in candidates) {
                try {
                    val decoder = started({ MediaCodec.createByCodecName(info.name) }, format, surface)
                    Diagnostics.info(TAG, "Low-latency decoder ${info.name}")
                    return decoder
                } catch (e: Exception) {
                    Diagnostics.warn(TAG, "Low-latency decoder ${info.name} failed; trying the next", e)
                }
            }
        }
        val decoder = started({ MediaCodec.createDecoderByType(mime) }, format, surface)
        Diagnostics.info(TAG, "Decoder ${decoder.name}")
        return decoder
    }

    /** Creates, configures and starts one decoder; on any failure releases it and rethrows. */
    private fun started(create: () -> MediaCodec, format: MediaFormat, surface: Surface): MediaCodec {
        val decoder = create()
        try {
            decoder.configure(format, surface, null, 0)
            decoder.start()
            return decoder
        } catch (e: Exception) {
            runCatching { decoder.release() }
            throw e
        }
    }

    @Synchronized
    fun decode(frame: FrameRef) {
        val decoder = codec ?: return
        if (!configured) return

        // Wait (briefly) for an input buffer instead of dropping. Dropping a P-frame
        // corrupts the stream until the next keyframe; real pacing is handled by the
        // Mac's backpressure (it skips capture frames when TCP is full).
        var inputIndex = -1
        var waitedUs = 0L
        while (inputIndex < 0) {
            inputIndex = decoder.dequeueInputBuffer(WAIT_SLICE_US)
            if (inputIndex < 0) {
                waitedUs += WAIT_SLICE_US
                check(waitedUs < MAX_WAIT_US) { "Decoder input stalled; reconnecting" }
            }
        }

        val inputBuffer = checkNotNull(decoder.getInputBuffer(inputIndex))
        inputBuffer.clear()
        val total = frame.annexBSize
        if (total > inputBuffer.remaining()) {
            decoder.queueInputBuffer(inputIndex, 0, 0, frame.ptsMicros, 0)
            error("Video frame exceeds decoder input capacity")
        }

        // Single copy: NALs go straight from the read buffer into the codec buffer.
        for (i in frame.nalOffsets.indices) {
            inputBuffer.put(START_CODE)
            inputBuffer.put(frame.payload, frame.nalOffsets[i], frame.nalLengths[i])
        }
        val flags = if (frame.isKeyframe) MediaCodec.BUFFER_FLAG_KEY_FRAME else 0
        // Tablet clock; drainOutput compares it with the time the decoded frame comes out.
        if (queued.size > MAX_PENDING) queued.clear()
        queued[frame.ptsMicros] = System.nanoTime()
        decoder.queueInputBuffer(inputIndex, 0, total, frame.ptsMicros, flags)
    }

    private fun drainOutput(decoder: MediaCodec, active: AtomicBoolean) {
        val outputInfo = MediaCodec.BufferInfo()
        // Measured here on the tablet clock. OnFrameRenderedListener's render time is not usable:
        // Qualcomm decoders report the presentation time (the host's capture clock) there.
        val intervals = FrameIntervals()
        try {
            while (active.get()) {
                val index = decoder.dequeueOutputBuffer(outputInfo, WAIT_SLICE_US)
                when {
                    index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED ->
                        Log.d(TAG, "Output format changed")
                    index >= 0 -> {
                        if (outputInfo.size > 0) {
                            // Logcat only: a summary every 10 s would crowd out connection events.
                            intervals
                                .rendered(System.nanoTime(), queued.remove(outputInfo.presentationTimeUs))
                                ?.let { Log.i(TAG, it.line()) }
                        }
                        decoder.releaseOutputBuffer(index, outputInfo.size > 0)
                        check(outputInfo.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM == 0) { "Unexpected video end of stream" }
                    }
                }
            }
        } catch (e: Exception) {
            if (active.get()) {
                Diagnostics.warn(TAG, "Video output failed", e)
                onOutputFailure()
            }
        }
    }

    @Synchronized
    fun release() {
        configured = false
        outputRunning.set(false)
        // The output worker never takes this object's monitor. Join before releasing
        // MediaCodec so neither input nor output can access a released codec.
        var interrupted = false
        while (outputThread?.isAlive == true) {
            try {
                outputThread?.join()
            } catch (_: InterruptedException) {
                interrupted = true
            }
        }
        outputThread = null
        val previous = codec
        codec = null
        try {
            previous?.stop()
        } catch (e: Exception) {
            Log.w(TAG, "Decoder stop: ${e.message}")
        } finally {
            try {
                previous?.release()
            } catch (e: Exception) {
                Log.w(TAG, "Decoder release: ${e.message}")
            }
        }
        if (interrupted) Thread.currentThread().interrupt()
    }

    companion object {
        private const val TAG = "SubMonitor.Decoder"
        private const val WAIT_SLICE_US = 10_000L
        private const val MAX_WAIT_US = 250_000L
        /** Frames the decoder dropped never render; forget them rather than grow forever. */
        private const val MAX_PENDING = 240
        private val START_CODE = byteArrayOf(0, 0, 0, 1)
    }
}
