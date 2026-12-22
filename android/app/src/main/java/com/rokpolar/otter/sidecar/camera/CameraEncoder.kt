package com.rokpolar.otter.sidecar.camera

import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.view.Surface

/** H.264 out of what is drawn on [surface]. Reports on its own thread, so drawing can't block it. */
internal class CameraEncoder(
    width: Int,
    height: Int,
    fps: Int,
    kbps: Int,
    private val onFormat: (sps: ByteArray, pps: ByteArray) -> Unit,
    private val onFrame: (idr: Boolean, ptsMicros: Long, nals: List<ByteArray>) -> Unit,
    private val onError: (Exception) -> Unit,
) {
    private val thread = HandlerThread("OtterCameraEncoder").apply { start() }
    private val codec: MediaCodec
    val surface: Surface
    private var described = false
    private var released = false
    private var askedIdr = 0L

    init {
        var created: MediaCodec? = null
        try {
            created = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
            created.setCallback(callback(), Handler(thread.looper))
            try {
                created.configure(format(width, height, fps, kbps), null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            } catch (_: Exception) {
                // Some encoders refuse a profile or rate mode instead of choosing the nearest.
                created.reset()
                created.setCallback(callback(), Handler(thread.looper))
                created.configure(plainFormat(width, height, fps, kbps), null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            }
            surface = created.createInputSurface()
            created.start()
            codec = created
        } catch (error: Exception) {
            created?.release()
            thread.quitSafely()
            throw error
        }
    }

    /** At most twice a second: key frames are what a slow connection can take least. */
    @Synchronized
    fun requestIdr() {
        val now = SystemClock.elapsedRealtime()
        if (released || now - askedIdr < IDR_INTERVAL_MILLIS) return
        askedIdr = now
        set(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0)
    }

    @Synchronized
    fun setBitrate(kbps: Int) {
        if (!released) set(MediaCodec.PARAMETER_KEY_VIDEO_BITRATE, kbps * 1000)
    }

    private fun set(key: String, value: Int) {
        runCatching { codec.setParameters(Bundle().apply { putInt(key, value) }) }
    }

    @Synchronized
    fun release() {
        if (released) return
        released = true
        runCatching { codec.stop() }
        codec.release()
        surface.release()
        thread.quitSafely()
    }

    private fun callback() =
        object : MediaCodec.Callback() {
            override fun onInputBufferAvailable(codec: MediaCodec, index: Int) = Unit

            override fun onOutputFormatChanged(codec: MediaCodec, format: MediaFormat) {
                val sets = listOf("csd-0", "csd-1").mapNotNull(format::getByteBuffer)
                describe(sets.flatMap(H264Nals::split))
            }

            override fun onOutputBufferAvailable(codec: MediaCodec, index: Int, info: MediaCodec.BufferInfo) {
                val nals =
                    synchronized(this@CameraEncoder) {
                        if (released) return
                        try {
                            val buffer = codec.getOutputBuffer(index)
                            buffer?.position(info.offset)?.limit(info.offset + info.size)
                            val nals = buffer?.let(H264Nals::split).orEmpty()
                            codec.releaseOutputBuffer(index, false)
                            nals
                        } catch (error: IllegalStateException) {
                            onError(error)
                            return
                        }
                    }
                if (!described) describe(nals)
                // The computer puts the parameter sets from START in front of every IDR itself.
                val picture = nals.filter { H264Nals.type(it).let { t -> t == H264Nals.SLICE || t == H264Nals.IDR } }
                if (!described || picture.isEmpty()) return
                onFrame(picture.any { H264Nals.type(it) == H264Nals.IDR }, info.presentationTimeUs, picture)
            }

            override fun onError(codec: MediaCodec, error: MediaCodec.CodecException) = onError(error)
        }

    private fun describe(nals: List<ByteArray>) {
        if (described) return
        val sps = nals.firstOrNull { H264Nals.type(it) == H264Nals.SPS } ?: return
        val pps = nals.firstOrNull { H264Nals.type(it) == H264Nals.PPS } ?: return
        described = true
        onFormat(sps, pps)
    }

    private companion object {
        const val IDR_INTERVAL_MILLIS = 500L

        fun plainFormat(width: Int, height: Int, fps: Int, kbps: Int): MediaFormat =
            MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, width, height).apply {
                setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
                setInteger(MediaFormat.KEY_BIT_RATE, kbps * 1000)
                setInteger(MediaFormat.KEY_FRAME_RATE, fps)
                setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1)
                setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0)
                setInteger(MediaFormat.KEY_PRIORITY, 0)
                setInteger(MediaFormat.KEY_LATENCY, 1)
            }

        fun format(width: Int, height: Int, fps: Int, kbps: Int): MediaFormat =
            plainFormat(width, height, fps, kbps).apply {
                setInteger(MediaFormat.KEY_PROFILE, MediaCodecInfo.CodecProfileLevel.AVCProfileBaseline)
                setInteger(MediaFormat.KEY_LEVEL, MediaCodecInfo.CodecProfileLevel.AVCLevel31)
                setInteger(MediaFormat.KEY_BITRATE_MODE, MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR)
            }
    }
}
