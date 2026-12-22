package com.rokpolar.otter.sidecar.camera

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.SurfaceTexture
import android.hardware.camera2.CameraAccessException
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CameraMetadata
import android.hardware.camera2.CaptureRequest
import android.hardware.camera2.params.OutputConfiguration
import android.hardware.camera2.params.SessionConfiguration
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.util.Range
import android.view.Surface
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.protocol.CameraFacing
import com.rokpolar.otter.sidecar.protocol.CameraStopReason

/**
 * The real cameras. A pipeline opens only once the one before has closed, so switching between front
 * and back never has both open. [rotation] is the screen's Surface.ROTATION_ value.
 */
class Camera2Source(context: Context, private val rotation: () -> Int) : CameraSource {
    private val manager = context.getSystemService(CameraManager::class.java)
    private val power = context.getSystemService(PowerManager::class.java)
    private val ui = Handler(Looper.getMainLooper())
    private val started = lazy { HandlerThread("OtterCamera").apply { start() } }
    private val handler by lazy { Handler(started.value.looper) }
    private val cameras = OneAtATime()

    override fun facings(): List<CameraFacing> = CameraFacing.entries.filter { find(it) != null }

    override fun open(facing: CameraFacing, listener: CameraPipeline.Listener): CameraPipeline =
        Camera2Pipeline(manager, handler, rotation, { find(facing) }, listener, cameras::leave).also {
            handler.post { cameras.enter(it::open) }
        }

    override fun whenReleased(block: () -> Unit) {
        if (!started.isInitialized()) return block()
        handler.post {
            cameras.enter {
                ui.post(block)
                cameras.leave()
            }
        }
    }

    override fun watchHeat(changed: (Int) -> Unit): AutoCloseable {
        val listener = PowerManager.OnThermalStatusChangedListener(changed)
        power.addThermalStatusListener({ ui.post(it) }, listener)
        return AutoCloseable { power.removeThermalStatusListener(listener) }
    }

    /** After the last pipeline was closed. */
    fun release() {
        // Not before a camera that is still opening has been closed.
        if (started.isInitialized()) handler.post { cameras.enter { started.value.quitSafely() } }
    }

    private fun find(facing: CameraFacing): String? =
        try {
            manager.cameraIdList.firstOrNull { id ->
                val facts = manager.getCameraCharacteristics(id)
                facts[CameraCharacteristics.LENS_FACING] == LENS[facing] &&
                    // Leaves out depth and infrared sensors.
                    facts[CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES]?.contains(
                        CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_BACKWARD_COMPATIBLE
                    ) == true
            }
        } catch (_: CameraAccessException) {
            null
        } catch (_: IllegalArgumentException) {
            null // A USB camera that was just unplugged.
        }

    private companion object {
        val LENS =
            mapOf(
                CameraFacing.FRONT to CameraMetadata.LENS_FACING_FRONT,
                CameraFacing.BACK to CameraMetadata.LENS_FACING_BACK,
                CameraFacing.EXTERNAL to CameraMetadata.LENS_FACING_EXTERNAL,
            )
    }
}

/** Camera2 -> [UprightRenderer] -> [CameraEncoder]. All state but [closed] belongs to [handler]. */
private class Camera2Pipeline(
    private val manager: CameraManager,
    private val handler: Handler,
    private val rotation: () -> Int,
    private val find: () -> String?,
    private val listener: CameraPipeline.Listener,
    private val onReleased: () -> Unit,
) : CameraPipeline {
    @Volatile private var closed = false
    @Volatile private var encoder: CameraEncoder? = null
    private val pacer = FramePacer(CameraController.FPS)
    private var renderer: UprightRenderer? = null
    private var input: Surface? = null
    private var device: CameraDevice? = null
    private var session: CameraCaptureSession? = null
    private var fpsRanges = emptyList<Pair<Int, Int>>()
    private var kbps = CameraController.KBPS
    /** Asked the system for the camera and has no answer yet. It can't be taken back meanwhile. */
    private var opening = false
    private var holding = false

    /** On [handler], when it is this one's turn. */
    fun open() {
        holding = true
        if (closed) release() else attempt(::openCamera)
    }

    override fun requestIdr() {
        encoder?.requestIdr()
    }

    override fun capBitrate(kbps: Int) {
        handler.post {
            this.kbps = kbps
            encoder?.setBitrate(kbps)
        }
    }

    override fun limitFps(fps: Int) {
        handler.post {
            if (pacer.fps == fps) return@post
            pacer.fps = fps
            attempt(::request)
        }
    }

    override fun close() {
        closed = true
        // Ahead of frames that are waiting to be drawn.
        handler.postAtFrontOfQueue(::release)
    }

    /** Runs a step unless closed, and turns what goes wrong into the reason the camera ended. */
    private fun attempt(step: () -> Unit) {
        if (closed) return
        try {
            step()
        } catch (error: SecurityException) {
            fail(CameraStopReason.PERMISSION, error)
        } catch (error: CameraAccessException) {
            fail(
                when (error.reason) {
                    CameraAccessException.CAMERA_DISABLED -> CameraStopReason.PERMISSION
                    CameraAccessException.CAMERA_IN_USE,
                    CameraAccessException.MAX_CAMERAS_IN_USE,
                    CameraAccessException.CAMERA_DISCONNECTED -> CameraStopReason.PREEMPTED
                    else -> CameraStopReason.ERROR
                },
                error,
            )
        } catch (error: Exception) {
            fail(CameraStopReason.ERROR, error)
        }
    }

    private fun fail(reason: CameraStopReason, error: Exception? = null) {
        if (closed) return
        closed = true
        Diagnostics.warn("Otter.Camera", "Camera ended: $reason", error)
        handler.post(::release)
        listener.onEnded(reason)
    }

    @SuppressLint("MissingPermission") // attempt() turns a missing permission into its own reason.
    private fun openCamera() {
        val id = checkNotNull(find()) { "The camera is gone" }
        val facts = manager.getCameraCharacteristics(id)
        val callback =
            object : CameraDevice.StateCallback() {
                override fun onOpened(camera: CameraDevice) {
                    opening = false
                    device = camera
                    if (closed) release() else attempt { startCapture(camera, facts) }
                }

                override fun onDisconnected(camera: CameraDevice) {
                    opening = false
                    device = camera
                    fail(CameraStopReason.PREEMPTED)
                    release()
                }

                override fun onError(camera: CameraDevice, error: Int) {
                    opening = false
                    device = camera
                    fail(
                        when (error) {
                            ERROR_CAMERA_IN_USE,
                            ERROR_MAX_CAMERAS_IN_USE -> CameraStopReason.PREEMPTED
                            ERROR_CAMERA_DISABLED -> CameraStopReason.PERMISSION
                            else -> CameraStopReason.ERROR
                        }
                    )
                    release()
                }
            }
        opening = true
        try {
            manager.openCamera(id, callback, handler)
        } catch (error: Exception) {
            opening = false
            throw error
        }
    }

    private fun startCapture(camera: CameraDevice, facts: CameraCharacteristics) {
        val sizes =
            facts[CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP]
                ?.getOutputSizes(SurfaceTexture::class.java)
                .orEmpty()
                .map { it.width to it.height }
        val (width, height) =
            checkNotNull(CameraGeometry.chooseSize(sizes, CameraController.WIDTH, CameraController.HEIGHT))
        val turned = facts[CameraCharacteristics.SENSOR_ORIENTATION] ?: 0
        val front = facts[CameraCharacteristics.LENS_FACING] == CameraMetadata.LENS_FACING_FRONT
        fpsRanges =
            facts[CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES].orEmpty().map { it.lower to it.upper }

        val encoder =
            CameraEncoder(
                CameraController.WIDTH,
                CameraController.HEIGHT,
                CameraController.FPS,
                kbps,
                onFormat = { sps, pps ->
                    listener.onFormat(sps, pps, CameraController.WIDTH, CameraController.HEIGHT, CameraController.FPS)
                },
                onFrame = { idr, pts, nals -> if (!closed) listener.onFrame(idr, pts, nals) },
                onError = { error -> handler.post { fail(CameraStopReason.ERROR, error) } },
            )
        this.encoder = encoder
        val renderer = UprightRenderer(encoder.surface, CameraController.WIDTH, CameraController.HEIGHT)
        this.renderer = renderer
        renderer.texture.setDefaultBufferSize(width, height)
        renderer.texture.setOnFrameAvailableListener(
            {
                attempt {
                    renderer.take()
                    // The clock the protocol asks for; sensor timestamps use another one on some devices.
                    val now = SystemClock.elapsedRealtimeNanos()
                    if (pacer.accepts(now)) {
                        val corners =
                            CameraGeometry.corners(
                                width, height, turned, rotation(), front,
                                CameraController.WIDTH, CameraController.HEIGHT,
                            )
                        renderer.draw(corners, now)
                    }
                }
            },
            handler,
        )
        val input = Surface(renderer.texture)
        this.input = input
        camera.createCaptureSession(
            SessionConfiguration(
                SessionConfiguration.SESSION_REGULAR,
                listOf(OutputConfiguration(input)),
                { handler.post(it) },
                object : CameraCaptureSession.StateCallback() {
                    override fun onConfigured(configured: CameraCaptureSession) {
                        session = configured
                        attempt(::request)
                    }

                    override fun onConfigureFailed(failed: CameraCaptureSession) = fail(CameraStopReason.ERROR)
                },
            )
        )
    }

    private fun request() {
        val camera = device ?: return
        val target = input ?: return
        val session = session ?: return
        val request = camera.createCaptureRequest(CameraDevice.TEMPLATE_RECORD)
        request.addTarget(target)
        CameraGeometry.chooseFpsRange(fpsRanges, pacer.fps)?.let { (low, high) ->
            request[CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE] = Range(low, high)
        }
        session.setRepeatingRequest(request.build(), null, handler)
    }

    private fun release() {
        closed = true
        session = null
        // Closing the device also ends its session.
        device?.close()
        device = null
        renderer?.release()
        renderer = null
        input?.release()
        input = null
        encoder?.release()
        encoder = null
        if (!holding || opening) return
        holding = false
        onReleased()
    }
}
