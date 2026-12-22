package com.rokpolar.otter.sidecar.camera

import kotlin.math.max
import kotlin.math.min

/** Turning the camera's picture upright. No Android types, so it can be checked without a camera. */
object CameraGeometry {
    /**
     * Where the corners of the camera picture go in the outgoing one, as x, y pairs from -1 to 1:
     * bottom left, bottom right, top left, top right.
     *
     * Android hands over the picture upright for the device's natural orientation, and the front
     * camera's as in a mirror. This turns it for how the device is held now ([displayRotation], a
     * Surface.ROTATION_ value) and undoes the mirror, because others have to be able to read what is
     * held up. The outgoing picture never changes shape, since apps on the computer can't follow
     * that: an upright device gets black bars at the sides.
     */
    fun corners(
        bufferWidth: Int,
        bufferHeight: Int,
        sensorOrientation: Int,
        displayRotation: Int,
        front: Boolean,
        outputWidth: Int,
        outputHeight: Int,
    ): FloatArray {
        val turnedSensor = sensorOrientation % 180 != 0
        val turnedDevice = displayRotation % 2 != 0
        val sideways = turnedSensor != turnedDevice
        val width = (if (sideways) bufferHeight else bufferWidth).toFloat()
        val height = (if (sideways) bufferWidth else bufferHeight).toFloat()
        val scale = min(outputWidth / width, outputHeight / height)
        val scaleX = width * scale / outputWidth
        val scaleY = height * scale / outputHeight
        val result = FloatArray(8)
        for (corner in 0 until 4) {
            var x = if (corner % 2 == 0) -1f else 1f
            var y = if (corner < 2) -1f else 1f
            // The device turned counterclockwise sees the world turned clockwise: turn it back.
            repeat(displayRotation) {
                val turned = -y
                y = x
                x = turned
            }
            if (front) x = -x
            result[corner * 2] = x * scaleX
            result[corner * 2 + 1] = y * scaleY
        }
        return result
    }

    /** The camera's own size nearest to what is sent: the same shape if there is one, not smaller. */
    fun chooseSize(available: List<Pair<Int, Int>>, width: Int, height: Int): Pair<Int, Int>? {
        fun area(size: Pair<Int, Int>) = size.first.toLong() * size.second
        val covers = available.filter { it.first >= width && it.second >= height }
        val sameShape = covers.filter { it.first * height == it.second * width }
        return sameShape.minByOrNull(::area) ?: covers.minByOrNull(::area) ?: available.maxByOrNull(::area)
    }

    /** The steadiest of the camera's frame rate ranges that goes up to [fps] and not beyond. */
    fun chooseFpsRange(available: List<Pair<Int, Int>>, fps: Int): Pair<Int, Int>? =
        available.filter { it.second <= fps }.maxWithOrNull(compareBy({ it.second }, { it.first }))
}

/** Lets through at most [fps] frames a second, whatever the camera delivers. */
class FramePacer(@Volatile var fps: Int) {
    private var due = Long.MIN_VALUE

    fun accepts(nowNanos: Long): Boolean {
        val interval = 1_000_000_000L / max(1, fps)
        // Camera frames arrive a little early or late; a quarter frame is not worth dropping one for.
        if (due != Long.MIN_VALUE && nowNanos < due - interval / 4) return false
        due = if (due == Long.MIN_VALUE || nowNanos - due > interval) nowNanos + interval else due + interval
        return true
    }
}
