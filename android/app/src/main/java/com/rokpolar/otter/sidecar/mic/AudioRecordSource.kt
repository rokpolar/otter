package com.rokpolar.otter.sidecar.mic

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Process
import android.os.SystemClock
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.protocol.MicStopReason

/** The real microphone, as plain 16-bit sound. */
class AudioRecordSource(private val context: Context) : MicSource {
    override val available: Boolean
        get() = context.packageManager.hasSystemFeature(PackageManager.FEATURE_MICROPHONE)

    override fun open(listener: MicCapture.Listener): MicCapture =
        AudioRecordCapture(context, listener).also { Thread(it, "OtterMic").start() }
}

private class AudioRecordCapture(
    private val context: Context,
    private val listener: MicCapture.Listener,
) : MicCapture, Runnable {
    private val lock = Any()
    /** Set only while it is recording. Starting can take long, and [close] must not wait for that. */
    private var recording: AudioRecord? = null
    @Volatile private var closed = false

    override fun close() {
        synchronized(lock) {
            closed = true
            // Wakes the blocked read; the recording thread then lets go of the rest. If it is still
            // starting, that thread lets go as soon as it has started, without reading anything.
            runCatching { recording?.stop() }
        }
    }

    override fun run() {
        Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO)
        val reason =
            try {
                capture()
            } catch (error: SecurityException) {
                Diagnostics.warn(TAG, "Microphone not allowed", error)
                MicStopReason.PERMISSION
            } catch (error: RuntimeException) {
                Diagnostics.warn(TAG, "Microphone failed", error)
                MicStopReason.ERROR
            }
        if (reason != null && !closed) listener.onEnded(reason)
    }

    /** Records until [close], and returns why it had to end if it wasn't that. */
    @SuppressLint("MissingPermission") // Checked right here; the user may still withdraw it later.
    private fun capture(): MicStopReason? {
        if (context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            return MicStopReason.PERMISSION
        }
        val smallest = AudioRecord.getMinBufferSize(MicController.SAMPLE_RATE, CHANNEL_MASK, ENCODING)
        if (smallest <= 0) return MicStopReason.ERROR
        if (closed) return null
        val record =
            AudioRecord.Builder()
                // The least processing on the tablet: the far end's voice comes out of the
                // computer's speakers, so only the meeting app there can take the echo out.
                .setAudioSource(MediaRecorder.AudioSource.VOICE_RECOGNITION)
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setSampleRate(MicController.SAMPLE_RATE)
                        .setChannelMask(CHANNEL_MASK)
                        .setEncoding(ENCODING)
                        .build()
                )
                .setBufferSizeInBytes(maxOf(smallest, BUFFERED_FRAMES * MicController.FRAME_BYTES))
                .build()
        try {
            if (closed) return null
            record.startRecording()
            synchronized(lock) {
                if (closed) return null
                recording = record
            }
            if (record.recordingState != AudioRecord.RECORDSTATE_RECORDING) return MicStopReason.PREEMPTED
            listener.onStarted()
            return pump(record)
        } finally {
            synchronized(lock) { recording = null }
            record.release()
        }
    }

    private fun pump(record: AudioRecord): MicStopReason? {
        val pcm = ByteArray(MicController.FRAME_BYTES)
        var filled = 0
        var frames = 0
        var silenced = 0
        while (!closed) {
            val read = record.read(pcm, filled, pcm.size - filled)
            if (closed) return null
            if (read <= 0) {
                Diagnostics.warn(TAG, "Reading the microphone failed ($read)")
                return MicStopReason.ERROR
            }
            filled += read
            if (filled < pcm.size) continue
            filled = 0
            // The clock the camera uses too. The first of these samples is one packet old.
            listener.onSound(SystemClock.elapsedRealtimeNanos() / 1000 - FRAME_MICROS, pcm)
            // Another app that goes first, or the system's microphone switch, leaves only silence.
            if (++frames % SILENCE_CHECK_FRAMES == 0) {
                silenced = if (record.activeRecordingConfiguration?.isClientSilenced == true) silenced + 1 else 0
                if (silenced == 2) return MicStopReason.PREEMPTED
            }
        }
        return null
    }

    private companion object {
        const val TAG = "Otter.Mic"
        const val CHANNEL_MASK = AudioFormat.CHANNEL_IN_MONO
        const val ENCODING = AudioFormat.ENCODING_PCM_16BIT
        const val FRAME_MICROS = 1_000_000L * MicController.FRAME_SAMPLES / MicController.SAMPLE_RATE
        /** Room for a recording thread that runs late. */
        const val BUFFERED_FRAMES = 4
        const val SILENCE_CHECK_FRAMES = 25
    }
}
