package com.rokpolar.otter.sidecar.ui

import android.view.OrientationEventListener.ORIENTATION_UNKNOWN
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class HalfTurnTest {
    /** The angle a tablet is held at when the screen shows upright in each ROTATION_ value. */
    private val upright = intArrayOf(0, 270, 180, 90)

    private fun HalfTurn.settled(angle: Int, screen: Int, from: Long = 0): Boolean {
        assertFalse(allows(angle, screen, from))
        return allows(angle, screen, from + HalfTurn.SETTLE_MILLIS)
    }

    @Test
    fun turnsOnlyUpsideDownFromEveryRotation() {
        for (rotation in 0..3) {
            for (held in 0..3) {
                val turns = HalfTurn(rotation).settled(upright[held], rotation)
                assertTrue("from $rotation to $held", turns == (held == (rotation + 2) % 4))
            }
        }
    }

    @Test
    fun waitsUntilTheTabletStaysUpsideDown() {
        val turn = HalfTurn(0)
        assertFalse(turn.isSettling(0))
        assertFalse(turn.allows(180, 0, 0))
        assertTrue(turn.isSettling(0))
        assertFalse(turn.allows(180, 0, HalfTurn.SETTLE_MILLIS - 1))
        // Leaving starts over.
        assertFalse(turn.allows(120, 0, HalfTurn.SETTLE_MILLIS))
        assertFalse(turn.isSettling(HalfTurn.SETTLE_MILLIS))
        assertTrue(turn.settled(180, 0, from = 2_000))
        assertFalse(turn.isSettling(2_000 + HalfTurn.SETTLE_MILLIS))
    }

    @Test
    fun acceptsAnAngleNearUpsideDownAcrossZero() {
        for (angle in listOf(330, 359, 0, 1, 30)) assertTrue("$angle", HalfTurn(2).settled(angle, 2))
        for (angle in listOf(329, 31)) assertFalse("$angle", HalfTurn(2).settled(angle, 2))
        for (angle in listOf(150, 210)) assertTrue("$angle", HalfTurn(0).settled(angle, 0))
        for (angle in listOf(149, 211)) assertFalse("$angle", HalfTurn(0).settled(angle, 0))
    }

    @Test
    fun aTabletLyingFlatKeepsTheScreen() {
        assertFalse(HalfTurn(1).settled(ORIENTATION_UNKNOWN, 1))
    }

    @Test
    fun holdsAgainOnceTurnedAndTurnsBack() {
        val turn = HalfTurn(1)
        assertTrue(turn.settled(90, 1))
        assertFalse(turn.allows(90, 3, 600))
        assertFalse(turn.allows(0, 3, 5_000)) // a quarter turn from the new rotation
        assertTrue(turn.settled(270, 3, from = 6_000))
        assertFalse(turn.allows(270, 1, 6_600))
    }

    @Test
    fun aHalfTurnGivenUpHoldsAgain() {
        val turn = HalfTurn(0)
        assertTrue(turn.settled(180, 0))
        assertFalse(turn.allows(90, 0, 600))
    }

    @Test
    fun aScreenLeftOnItsSideMayReturnEitherWay() {
        for (end in listOf(0, 2)) {
            val turn = HalfTurn(0)
            assertTrue(turn.settled(180, 0))
            assertTrue(turn.allows(180, 1, 600))
            assertTrue(turn.allows(270, 1, 700))
            assertTrue(turn.allows(ORIENTATION_UNKNOWN, 1, 800))
            assertFalse(turn.allows(upright[end], end, 900))
        }
    }
}
