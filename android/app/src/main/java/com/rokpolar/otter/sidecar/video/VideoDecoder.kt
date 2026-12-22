package com.rokpolar.otter.sidecar.video

import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaCodecList
import android.media.MediaFormat
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.Surface
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.protocol.ConfigMessage
import com.rokpolar.otter.sidecar.protocol.FrameRef
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicBoolean

class VideoDecoder(
    private val surface: Surface,
    private val onOutputFailure: () -> Unit,
    private val onFirstFrameRendered: (VideoDecoder) -> Unit,
) {
    val framesDecoded = java.util.concurrent.atomic.AtomicLong()
    val backlog: Int get() = queued.size
    private var codec: MediaCodec? = null
    /** What [codec] was set up for. */
    private var current: Triple<ConfigMessage, Int, Int>? = null
    /** Presentation time -> System.nanoTime() when the frame went into the decoder. */
    private val queued = ConcurrentHashMap<Long, Long>()
    private var outputRunning = AtomicBoolean(false)
    private var outputThread: Thread? = null

    /**
     * Over Wi-Fi the host repeats the configuration before the key frame that follows a dropped
     * frame. The running decoder takes that key frame as it is, so it is kept.
     */
    @Synchronized
    fun configure(config: ConfigMessage, width: Int, height: Int) {
        current?.let { (running, w, h) ->
            if (codec != null && w == width && h == height && config.hasSameParameters(running)) return
        }
        release()
        val format =
            MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, width, height).apply {
                setByteBuffer("csd-0", config.annexBSps)
                setByteBuffer("csd-1", config.annexBPps)
                setInteger(MediaFormat.KEY_PRIORITY, 0)
            }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            format.setInteger(MediaFormat.KEY_LOW_LATENCY, 1)
        }
        // Qualcomm: output each frame as soon as it is decoded instead of holding it for
        // picture reordering. The host never reorders (no B-frames). Other vendors ignore these.
        format.setInteger("vendor.qti-ext-dec-picture-order.enable", 1)
        format.setInteger("vendor.qti-ext-dec-low-latency.enable", 1)
        val decoder = createStartedDecoder(format, surface)
        codec = decoder
        current = Triple(config, width, height)
        val active = AtomicBoolean(true)
        val firstFrame = AtomicBoolean(true)
        decoder.setOnFrameRenderedListener(
            { _, _, _ ->
                if (active.get() && firstFrame.compareAndSet(true, false)) {
                    // Otherwise Android reports every frame, on the main thread.
                    decoder.setOnFrameRenderedListener(null, null)
                    Diagnostics.info(TAG, "First video frame rendered")
                    onFirstFrameRendered(this)
                }
            },
            Handler(Looper.getMainLooper()),
        )
        outputRunning = active
        // Drain independently of incoming frames: a static desktop may send just one.
        outputThread =
            Thread({ drainOutput(decoder, active) }, "OtterVideoOutput").also { it.start() }
        Diagnostics.info(TAG, "Decoder configured ${width}x$height")
    }

    /**
     * Selects a hardware decoder that advertises low latency when available, falling back to the
     * default AVC decoder if creation/configuration fails.
     */
    private fun createStartedDecoder(format: MediaFormat, surface: Surface): MediaCodec {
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
                    val decoder = startCodec({ MediaCodec.createByCodecName(info.name) }, format, surface)
                    Diagnostics.info(TAG, "Low-latency decoder ${info.name}")
                    return decoder
                } catch (e: Exception) {
                    Diagnostics.warn(TAG, "Low-latency decoder ${info.name} failed; trying the next", e)
                }
            }
        }
        val decoder = startCodec({ MediaCodec.createDecoderByType(mime) }, format, surface)
        Diagnostics.info(TAG, "Decoder ${decoder.name}")
        return decoder
    }

    private fun startCodec(
        create: () -> MediaCodec,
        format: MediaFormat,
        surface: Surface,
    ): MediaCodec {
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
        val decoder = checkNotNull(codec) { "Video frame arrived before configuration" }

        // Wait briefly for an input buffer instead of dropping a P-frame.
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

        frame.writeAnnexBTo(inputBuffer)
        val flags = if (frame.isKeyframe) MediaCodec.BUFFER_FLAG_KEY_FRAME else 0
        if (queued.size > MAX_PENDING) queued.clear()
        queued[frame.ptsMicros] = System.nanoTime()
        decoder.queueInputBuffer(inputIndex, 0, total, frame.ptsMicros, flags)
    }

    private fun drainOutput(decoder: MediaCodec, active: AtomicBoolean) {
        val outputInfo = MediaCodec.BufferInfo()
        val intervals = FrameIntervals()
        try {
            while (active.get()) {
                val index = decoder.dequeueOutputBuffer(outputInfo, OUTPUT_WAIT_US)
                when {
                    index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED ->
                        Log.d(TAG, "Output format changed")
                    index >= 0 -> {
                        if (outputInfo.size > 0) {
                            framesDecoded.incrementAndGet()
                            intervals
                                .rendered(System.nanoTime(), queued.remove(outputInfo.presentationTimeUs))
                                ?.let { Log.i(TAG, it.line()) }
                        }
                        decoder.releaseOutputBuffer(index, outputInfo.size > 0)
                        check(outputInfo.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM == 0) {
                            "Unexpected video end of stream"
                        }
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
        outputRunning.set(false)
        // Join before releasing MediaCodec so neither input nor output accesses a released codec.
        var interrupted = false
        while (outputThread?.isAlive == true) {
            try {
                outputThread?.join()
            } catch (_: InterruptedException) {
                interrupted = true
            }
        }
        outputThread = null
        queued.clear()
        val previous = codec
        codec = null
        current = null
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
        const val TAG = "Otter.Decoder"
        private const val WAIT_SLICE_US = 10_000L
        /** A decoded frame ends this wait at once; [release] may have to wait it out. */
        private const val OUTPUT_WAIT_US = 100_000L
        private const val MAX_WAIT_US = 250_000L
        /** Frames the decoder dropped never render; forget them rather than grow forever. */
        private const val MAX_PENDING = 240
    }
}
