package com.rokpolar.otter.sidecar.camera

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CameraGeometryTest {
    private val hd = 1280 to 720

    private fun corners(sensor: Int, display: Int, front: Boolean, size: Pair<Int, Int> = hd) =
        CameraGeometry.corners(size.first, size.second, sensor, display, front, 1280, 720)

    private fun assertCorners(expected: List<Pair<Float, Float>>, actual: FloatArray) =
        assertArrayEquals(expected.flatMap { it.toList() }.toFloatArray(), actual, 0.001f)

    @Test
    fun landscapeTabletFillsThePicture() {
        // Bottom left, bottom right, top left, top right stay where they are.
        assertCorners(listOf(-1f to -1f, 1f to -1f, -1f to 1f, 1f to 1f), corners(0, 0, front = false))
    }

    @Test
    fun frontCameraIsNotMirrored() {
        assertCorners(listOf(1f to -1f, -1f to -1f, 1f to 1f, -1f to 1f), corners(0, 0, front = true))
    }

    @Test
    fun phoneTurnedToLandscapeFillsThePicture() {
        // Natural portrait, turned counterclockwise: what was up is now on the left, so the picture
        // Android hands over (upright in portrait) is turned back a quarter counterclockwise.
        assertCorners(listOf(1f to -1f, 1f to 1f, -1f to -1f, -1f to 1f), corners(90, 1, front = false))
        assertCorners(listOf(-1f to 1f, -1f to -1f, 1f to 1f, 1f to -1f), corners(90, 3, front = false))
    }

    @Test
    fun frontCameraTurnsTheOtherWay() {
        // It looks back at the user, so for it the device turned clockwise.
        assertCorners(listOf(-1f to -1f, -1f to 1f, 1f to -1f, 1f to 1f), corners(270, 1, front = true))
        assertCorners(listOf(1f to 1f, 1f to -1f, -1f to 1f, -1f to -1f), corners(270, 3, front = true))
    }

    @Test
    fun uprightPhoneGetsBarsAtTheSides() {
        val width = 720f * 720 / 1280 / 1280
        assertCorners(
            listOf(-width to -1f, width to -1f, -width to 1f, width to 1f),
            corners(90, 0, front = false),
        )
    }

    @Test
    fun halfTurnTurnsBoth() {
        assertCorners(listOf(1f to 1f, -1f to 1f, 1f to -1f, -1f to -1f), corners(0, 2, front = false))
    }

    @Test
    fun squarerCameraKeepsItsShape() {
        val drawn = corners(0, 0, front = false, size = 1600 to 1200)
        assertEquals(0.75f, drawn[2], 0.001f)
        assertEquals(1f, drawn[5], 0.001f)
    }

    @Test
    fun picksTheSmallestSizeOfTheSameShapeThatCoversThePicture() {
        val sizes = listOf(4000 to 3000, 1920 to 1080, 1280 to 960, 1280 to 720, 640 to 480)
        assertEquals(hd, CameraGeometry.chooseSize(sizes, 1280, 720))
        assertEquals(1920 to 1080, CameraGeometry.chooseSize(sizes - hd, 1280, 720))
        assertEquals(1280 to 960, CameraGeometry.chooseSize(listOf(4000 to 3000, 1280 to 960), 1280, 720))
        assertEquals(640 to 480, CameraGeometry.chooseSize(listOf(320 to 240, 640 to 480), 1280, 720))
        assertNull(CameraGeometry.chooseSize(emptyList(), 1280, 720))
    }

    @Test
    fun picksTheSteadiestFrameRateWithinTheLimit() {
        val ranges = listOf(7 to 30, 15 to 15, 30 to 30, 30 to 60, 15 to 30)
        assertEquals(30 to 30, CameraGeometry.chooseFpsRange(ranges, 30))
        assertEquals(15 to 15, CameraGeometry.chooseFpsRange(ranges, 15))
        assertNull(CameraGeometry.chooseFpsRange(listOf(30 to 60), 30))
    }

    private fun accepted(cameraFps: Int, limit: Int, jitterNanos: Long = 0): Int {
        val pacer = FramePacer(limit)
        return (0 until cameraFps * 2).count { frame ->
            pacer.accepts(frame * 1_000_000_000L / cameraFps + if (frame % 2 == 0) jitterNanos else -jitterNanos)
        }
    }

    @Test
    fun pacerHalvesAThirtyFrameCameraAndLeavesASlowerOneAlone() {
        assertEquals(60, accepted(cameraFps = 30, limit = 30))
        assertEquals(60, accepted(cameraFps = 30, limit = 30, jitterNanos = 3_000_000))
        assertEquals(48, accepted(cameraFps = 24, limit = 30))
        assertTrue(accepted(cameraFps = 30, limit = 15) in 29..31)
        assertTrue(accepted(cameraFps = 60, limit = 30) in 59..61)
    }
}
