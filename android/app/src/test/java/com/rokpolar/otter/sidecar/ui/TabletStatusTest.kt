package com.rokpolar.otter.sidecar.ui

import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.ui.TabletState.Link
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TabletStatusTest {
    private val waiting = TabletState()

    @Test
    fun waitingSaysWhatToDo() {
        assertEquals(Step.WAITING, waiting.step)
        assertEquals(R.string.waiting_hint, waiting.hint)
        assertEquals(R.string.waiting_hint_saved, waiting.copy(offersSaved = true).hint)
        val found = waiting.copy(found = true)
        assertEquals(R.string.computer_found, found.title)
        assertNull(found.hint)
        assertEquals(R.string.waiting, found.copy(offersSaved = true).title)
        assertEquals(R.string.wifi_error_token, waiting.copy(problem = R.string.wifi_error_token).hint)
    }

    @Test
    fun cableHelpComesOnlyWhenTheCableDoesNotConnect() {
        assertEquals(R.string.waiting_hint, waiting.copy(cable = true).hint)
        val stuck = waiting.copy(cable = true, cableStuck = true)
        assertEquals(R.string.usb_debugging_off, stuck.hint)
        assertEquals(R.string.usb_open_computer, stuck.copy(debugging = true).hint)
        assertEquals(R.string.usb_auto_blocker, stuck.copy(debugging = true, samsung = true).hint)
    }

    @Test
    fun pairingGoesFromSearchingToAsking() {
        assertEquals(Step.SEARCHING, waiting.copy(pairing = PairingFlow.Stage.SEARCHING).step)
        assertEquals(Step.ASKING, waiting.copy(pairing = PairingFlow.Stage.ASKING).step)
    }

    @Test
    fun aLostComputerStaysLostUntilItsScreenIsBack() {
        val lost = waiting.copy(lost = true)
        assertEquals(Step.LOST, lost.step)
        assertEquals(R.string.check_cable, lost.hint)
        assertEquals(R.string.check_computer, lost.copy(cable = true).hint)
        assertEquals(R.string.check_wifi, lost.copy(wifi = true).hint)
        assertEquals(Step.CONNECTING, lost.copy(link = Link.CONNECTED).step)
        assertEquals(Step.LIVE, lost.copy(link = Link.STREAMING).step)
    }

    @Test
    fun disconnectingHoldsEverything() {
        assertEquals(Step.STOPPED, waiting.copy(stopped = true, cable = true, lost = true).step)
        assertNull(waiting.copy(stopped = true).hint)
    }

    @Test
    fun wifiShowsWhyItIsStillConnecting() {
        val connecting = waiting.copy(wifi = true)
        assertEquals(Step.CONNECTING, connecting.step)
        assertNull(connecting.hint)
        assertEquals(R.string.wifi_error_busy, connecting.copy(problem = R.string.wifi_error_busy).hint)
    }

    @Test
    fun thePictureComesCloserAsTheConnectionDoes() {
        val connecting = waiting.copy(link = Link.CONNECTED).desk
        assertTrue(waiting.desk.gap > connecting.gap)
        assertTrue(connecting.gap > waiting.copy(link = Link.STREAMING).desk.gap)
        assertEquals(Desk.Link.DASHES, connecting.link)
        assertEquals(Desk.Link.DOTS, waiting.copy(wifi = true).desk.link)
        assertEquals(Desk.Link.CUT, waiting.copy(lost = true).desk.link)
    }

    @Test
    fun thePictureShowsAComputerOnlyWhenOneAnswers() {
        assertFalse(waiting.desk.computerHere)
        assertTrue(waiting.copy(found = true).desk.computerHere)
        assertFalse(waiting.copy(found = true, offersSaved = true).desk.computerHere)
        assertTrue(waiting.copy(pairing = PairingFlow.Stage.ASKING).desk.computerHere)
        assertFalse(waiting.copy(stopped = true).desk.computerHere)
    }

    @Test
    fun koreanLinesBreakBetweenWords() {
        val joiner = "\u2060"
        assertEquals("있${joiner}습${joiner}니${joiner}다 USB", keepWords("있습니다 USB"))
        assertEquals("Waiting for a computer", keepWords("Waiting for a computer"))
    }

    @Test
    fun connectionDetailsFollowTheSwitchWhileStreaming() {
        for (stripOpen in listOf(false, true)) {
            assertTrue(showsStats(on = true, streaming = true, stripOpen, windowWidthDp = 1280))
            assertFalse(showsStats(on = false, streaming = true, stripOpen, windowWidthDp = 1280))
            assertFalse(showsStats(on = true, streaming = false, stripOpen, windowWidthDp = 1280))
        }
    }

    @Test
    fun connectionDetailsWaitForTheStripToCloseInANarrowWindow() {
        assertFalse(showsStats(on = true, streaming = true, stripOpen = true, windowWidthDp = 411))
        assertTrue(showsStats(on = true, streaming = true, stripOpen = false, windowWidthDp = 411))
    }

    @Test
    fun priorityIsTheNearestBitrate() {
        assertEquals(listOf(8, 18, 30), listOf(4, 20, 30).map(::nearestPriority))
    }
}
