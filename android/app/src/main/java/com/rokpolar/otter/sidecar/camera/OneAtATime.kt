package com.rokpolar.otter.sidecar.camera

/** Hands something out to one user at a time, in order. Used on a single thread. */
internal class OneAtATime {
    private var taken = false
    private val waiting = ArrayDeque<() -> Unit>()

    /** Runs [turn] once everyone before it has called [leave]. */
    fun enter(turn: () -> Unit) {
        if (taken) {
            waiting.addLast(turn)
        } else {
            taken = true
            turn()
        }
    }

    fun leave() {
        val next = waiting.removeFirstOrNull()
        if (next == null) taken = false else next()
    }
}
