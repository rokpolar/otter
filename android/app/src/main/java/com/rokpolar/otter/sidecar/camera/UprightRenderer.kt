package com.rokpolar.otter.sidecar.camera

import android.graphics.SurfaceTexture
import android.opengl.EGL14
import android.opengl.EGLConfig
import android.opengl.EGLContext
import android.opengl.EGLDisplay
import android.opengl.EGLExt
import android.opengl.EGLSurface
import android.opengl.GLES11Ext
import android.opengl.GLES20
import android.view.Surface
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.FloatBuffer

/**
 * Draws camera frames upright on the encoder's surface. The camera could write there directly, but
 * then the picture would keep the sensor's orientation: a video file can carry a note to turn it, a
 * webcam can't. Stays on the GPU. Everything, including release, runs on the thread that made it.
 */
internal class UprightRenderer(output: Surface, private val width: Int, private val height: Int) {
    private var display: EGLDisplay = EGL14.EGL_NO_DISPLAY
    private var context: EGLContext = EGL14.EGL_NO_CONTEXT
    private var target: EGLSurface = EGL14.EGL_NO_SURFACE
    private val transform = FloatArray(16)
    private val vertices = floats(8)
    private var program = 0

    /** Where the camera writes. */
    val texture: SurfaceTexture

    init {
        try {
            connect(output)
            program = link()
            texture = SurfaceTexture(createTexture())
        } catch (error: RuntimeException) {
            disconnect()
            throw error
        }
    }

    /** Takes the camera's newest frame. Every frame has to be taken, also those not drawn. */
    fun take() = texture.updateTexImage()

    fun draw(corners: FloatArray, timeNanos: Long) {
        texture.getTransformMatrix(transform)
        vertices.clear()
        vertices.put(corners).flip()
        GLES20.glViewport(0, 0, width, height)
        GLES20.glClearColor(0f, 0f, 0f, 1f)
        GLES20.glClear(GLES20.GL_COLOR_BUFFER_BIT)
        GLES20.glUseProgram(program)
        GLES20.glUniformMatrix4fv(GLES20.glGetUniformLocation(program, "transform"), 1, false, transform, 0)
        attribute("position", vertices)
        attribute("corner", TEXTURE_CORNERS)
        GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4)
        EGLExt.eglPresentationTimeANDROID(display, target, timeNanos)
        check(EGL14.eglSwapBuffers(display, target)) { "The encoder took no frame" }
    }

    fun release() {
        texture.release()
        disconnect()
    }

    private fun attribute(name: String, values: FloatBuffer) {
        val location = GLES20.glGetAttribLocation(program, name)
        GLES20.glEnableVertexAttribArray(location)
        GLES20.glVertexAttribPointer(location, 2, GLES20.GL_FLOAT, false, 0, values)
    }

    private fun connect(output: Surface) {
        display = EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY)
        val version = IntArray(2)
        check(EGL14.eglInitialize(display, version, 0, version, 1)) { "No EGL display" }
        val configs = arrayOfNulls<EGLConfig>(1)
        val count = IntArray(1)
        val wanted =
            intArrayOf(
                EGL14.EGL_RED_SIZE, 8,
                EGL14.EGL_GREEN_SIZE, 8,
                EGL14.EGL_BLUE_SIZE, 8,
                EGL14.EGL_RENDERABLE_TYPE, EGL14.EGL_OPENGL_ES2_BIT,
                EGL_RECORDABLE_ANDROID, 1,
                EGL14.EGL_NONE,
            )
        check(EGL14.eglChooseConfig(display, wanted, 0, configs, 0, 1, count, 0) && count[0] > 0) {
            "No EGL config for video"
        }
        val version2 = intArrayOf(EGL14.EGL_CONTEXT_CLIENT_VERSION, 2, EGL14.EGL_NONE)
        context = EGL14.eglCreateContext(display, configs[0], EGL14.EGL_NO_CONTEXT, version2, 0)
        check(context != EGL14.EGL_NO_CONTEXT) { "No EGL context" }
        target = EGL14.eglCreateWindowSurface(display, configs[0], output, intArrayOf(EGL14.EGL_NONE), 0)
        check(target != EGL14.EGL_NO_SURFACE) { "No EGL surface" }
        check(EGL14.eglMakeCurrent(display, target, target, context)) { "EGL refused the surface" }
    }

    private fun disconnect() {
        if (display == EGL14.EGL_NO_DISPLAY) return
        EGL14.eglMakeCurrent(display, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_CONTEXT)
        if (target != EGL14.EGL_NO_SURFACE) EGL14.eglDestroySurface(display, target)
        if (context != EGL14.EGL_NO_CONTEXT) EGL14.eglDestroyContext(display, context)
        EGL14.eglReleaseThread()
        // Not eglTerminate: the display belongs to the whole app, and the system draws with it too.
        display = EGL14.EGL_NO_DISPLAY
    }

    private fun link(): Int {
        val linked = GLES20.glCreateProgram()
        for ((type, source) in listOf(GLES20.GL_VERTEX_SHADER to VERTEX, GLES20.GL_FRAGMENT_SHADER to FRAGMENT)) {
            val shader = GLES20.glCreateShader(type)
            GLES20.glShaderSource(shader, source)
            GLES20.glCompileShader(shader)
            GLES20.glAttachShader(linked, shader)
        }
        GLES20.glLinkProgram(linked)
        val status = IntArray(1)
        GLES20.glGetProgramiv(linked, GLES20.GL_LINK_STATUS, status, 0)
        check(status[0] == GLES20.GL_TRUE) { "Shader: ${GLES20.glGetProgramInfoLog(linked)}" }
        return linked
    }

    private fun createTexture(): Int {
        val id = IntArray(1)
        GLES20.glGenTextures(1, id, 0)
        val kind = GLES11Ext.GL_TEXTURE_EXTERNAL_OES
        GLES20.glBindTexture(kind, id[0])
        GLES20.glTexParameteri(kind, GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_LINEAR)
        GLES20.glTexParameteri(kind, GLES20.GL_TEXTURE_MAG_FILTER, GLES20.GL_LINEAR)
        GLES20.glTexParameteri(kind, GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_CLAMP_TO_EDGE)
        GLES20.glTexParameteri(kind, GLES20.GL_TEXTURE_WRAP_T, GLES20.GL_CLAMP_TO_EDGE)
        return id[0]
    }

    private companion object {
        /** EGL_ANDROID_recordable; not in the SDK's constants. */
        const val EGL_RECORDABLE_ANDROID = 0x3142

        /** The same order as CameraGeometry.corners. */
        val TEXTURE_CORNERS: FloatBuffer =
            floats(8).apply { put(floatArrayOf(0f, 0f, 1f, 0f, 0f, 1f, 1f, 1f)).flip() }

        const val VERTEX =
            """
            uniform mat4 transform;
            attribute vec4 position;
            attribute vec4 corner;
            varying vec2 at;
            void main() {
                gl_Position = position;
                at = (transform * corner).xy;
            }
            """

        const val FRAGMENT =
            """
            #extension GL_OES_EGL_image_external : require
            precision mediump float;
            varying vec2 at;
            uniform samplerExternalOES picture;
            void main() {
                gl_FragColor = texture2D(picture, at);
            }
            """

        fun floats(count: Int): FloatBuffer =
            ByteBuffer.allocateDirect(count * 4).order(ByteOrder.nativeOrder()).asFloatBuffer()
    }
}
