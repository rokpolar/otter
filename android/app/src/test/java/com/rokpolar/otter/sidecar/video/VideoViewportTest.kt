package com.rokpolar.otter.sidecar.video

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class VideoViewportTest {
    @Test
    fun letterboxFitsTheNarrowerAxisAndResetsZoom() {
        val viewport = VideoViewport()
        viewport.panBy(10f, 10f)
        assertTrue(viewport.letterbox(100, 100, 200, 100))
        assertEquals(100, viewport.baseWidth)
        assertEquals(50, viewport.baseHeight)
        assertEquals(1f, viewport.zoom, 0f)
        assertEquals(0f, viewport.panX, 0f)
        assertEquals(0f, viewport.panY, 0f)
    }

    @Test
    fun letterboxIgnoresEmptySizes() {
        val viewport = VideoViewport()
        assertFalse(viewport.letterbox(0, 100, 200, 100))
        assertFalse(viewport.letterbox(100, 100, 0, 100))
        assertNull(viewport.layout(100, 100))
    }

    @Test
    fun zoomAroundKeepsTheFocalPoint() {
        val viewport = VideoViewport()
        assertTrue(viewport.letterbox(100, 100, 100, 50))
        assertTrue(viewport.zoomAround(2f, 80f, 20f, 100, 100))
        assertEquals(2f, viewport.zoom, 0f)
        assertEquals(-30f, viewport.panX, 0f)
        assertEquals(30f, viewport.panY, 0f)
    }

    @Test
    fun layoutClampsPanToTheOverflow() {
        val viewport = VideoViewport()
        assertTrue(viewport.letterbox(100, 100, 100, 100))
        assertTrue(viewport.zoomAround(2f, 50f, 50f, 100, 100))
        viewport.panBy(1000f, -1000f)
        val frame = requireNotNull(viewport.layout(100, 100))
        assertEquals(200, frame.width)
        assertEquals(200, frame.height)
        assertEquals(50f, frame.panX, 0f)
        assertEquals(-50f, frame.panY, 0f)
    }

    @Test
    fun zoomStopsAtFour() {
        val viewport = VideoViewport()
        assertTrue(viewport.letterbox(100, 100, 100, 100))
        assertTrue(viewport.zoomAround(10f, 50f, 50f, 100, 100))
        assertEquals(4f, viewport.zoom, 0f)
        assertFalse(viewport.zoomAround(2f, 80f, 20f, 100, 100))
        assertEquals(0f, viewport.panX, 0f)
    }

    @Test
    fun tinyZoomSnapsBackToIdentity() {
        val viewport = VideoViewport()
        assertTrue(viewport.letterbox(100, 100, 100, 100))
        assertTrue(viewport.zoomAround(1.01f, 10f, 10f, 100, 100))
        assertEquals(1f, viewport.zoom, 0f)
        assertEquals(0f, viewport.panX, 0f)
        assertEquals(0f, viewport.panY, 0f)
    }

    @Test
    fun unchangedZoomDoesNotMovePan() {
        val viewport = VideoViewport()
        assertTrue(viewport.letterbox(100, 100, 100, 100))
        assertFalse(viewport.zoomAround(1f, 80f, 20f, 100, 100))
        assertEquals(0f, viewport.panX, 0f)
        assertEquals(0f, viewport.panY, 0f)
    }
}
