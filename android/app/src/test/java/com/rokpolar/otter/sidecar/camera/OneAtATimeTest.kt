package com.rokpolar.otter.sidecar.camera

import org.junit.Assert.assertEquals
import org.junit.Test

class OneAtATimeTest {
    @Test
    fun theNextOneWaitsForTheOneBefore() {
        val turns = OneAtATime()
        val log = mutableListOf<String>()
        turns.enter { log += "front" }
        turns.enter { log += "back" }
        turns.enter {
            log += "scanner"
            turns.leave()
        }
        assertEquals(listOf("front"), log)
        turns.leave()
        assertEquals(listOf("front", "back"), log)
        turns.leave()
        assertEquals(listOf("front", "back", "scanner"), log)
        turns.enter { log += "again" }
        assertEquals("again", log.last())
    }
}
