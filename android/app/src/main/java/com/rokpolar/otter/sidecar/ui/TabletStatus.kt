package com.rokpolar.otter.sidecar.ui

import androidx.annotation.StringRes
import com.rokpolar.otter.sidecar.R

/** The step the screen shows. One sentence says it, and its buttons follow from it. */
enum class Step {
    WAITING,
    SEARCHING,
    ASKING,
    CONNECTING,
    LIVE,
    LOST,
    STOPPED,
}

/** What the picture of the computer and the tablet shows. */
data class Desk(val gap: Float, val computerHere: Boolean, val link: Link = Link.NONE, val flows: Boolean = false) {
    enum class Link {
        NONE,
        DOTS,
        DASHES,
        CUT,
    }
}

/** What the activity knows, without Android types, so the rules run in JVM unit tests. */
data class TabletState(
    val link: Link = Link.IDLE,
    val pairing: PairingFlow.Stage = PairingFlow.Stage.IDLE,
    /** The user disconnected: nothing connects until they ask for it. */
    val stopped: Boolean = false,
    /** A running session ended and hasn't come back. */
    val lost: Boolean = false,
    /** Connecting over Wi-Fi to a computer the user (or auto-connect) picked. */
    val wifi: Boolean = false,
    val cable: Boolean = false,
    /** The cable has been in for a while and nothing connected. */
    val cableStuck: Boolean = false,
    val debugging: Boolean = false,
    val samsung: Boolean = false,
    /** Saved computers are offered instead of the six boxes. */
    val offersSaved: Boolean = false,
    val found: Boolean = false,
    /** Why the last attempt failed. */
    @StringRes val problem: Int? = null,
) {
    enum class Link {
        IDLE,
        CONNECTED,
        STREAMING,
    }

    val step: Step
        get() =
            when {
                link == Link.STREAMING -> Step.LIVE
                pairing == PairingFlow.Stage.SEARCHING -> Step.SEARCHING
                pairing == PairingFlow.Stage.ASKING -> Step.ASKING
                stopped -> Step.STOPPED
                link == Link.CONNECTED -> Step.CONNECTING
                lost -> Step.LOST
                wifi -> Step.CONNECTING
                else -> Step.WAITING
            }

    /** Some titles take the computer's name. */
    @get:StringRes
    val title: Int
        get() =
            when (step) {
                Step.WAITING ->
                    if (found && !offersSaved) R.string.computer_found else R.string.waiting
                Step.SEARCHING -> R.string.searching
                Step.ASKING -> R.string.allow_on_computer
                Step.CONNECTING, Step.LIVE -> R.string.connecting
                Step.LOST -> R.string.lost
                Step.STOPPED -> R.string.stopped
            }

    @get:StringRes
    val hint: Int?
        get() =
            when (step) {
                Step.WAITING ->
                    when {
                        problem != null -> problem
                        cableStuck -> cableHelp
                        offersSaved -> R.string.waiting_hint_saved
                        found -> null
                        else -> R.string.waiting_hint
                    }
                Step.LOST ->
                    when {
                        problem != null -> problem
                        wifi -> R.string.check_wifi
                        cable -> R.string.check_computer
                        else -> R.string.check_cable
                    }
                Step.CONNECTING -> problem
                else -> null
            }

    /** The gaps are the ones of the computer apps' picture. */
    val desk: Desk
        get() =
            when (step) {
                Step.WAITING -> Desk(70f, computerHere = found && !offersSaved)
                Step.SEARCHING, Step.STOPPED -> Desk(70f, computerHere = false)
                Step.ASKING -> Desk(70f, computerHere = true, Desk.Link.DOTS)
                Step.CONNECTING ->
                    Desk(40f, computerHere = true, if (wifi) Desk.Link.DOTS else Desk.Link.DASHES, flows = true)
                Step.LOST -> Desk(64f, computerHere = false, Desk.Link.CUT)
                Step.LIVE -> Desk(6f, computerHere = true)
            }

    private val cableHelp: Int
        @StringRes
        get() =
            when {
                !debugging -> R.string.usb_debugging_off
                samsung -> R.string.usb_auto_blocker
                else -> R.string.usb_open_computer
            }
}

/** Joins the letters of each word: Android would otherwise break a line inside a Korean word. */
fun keepWords(text: String): String = text.replace(Regex("(?<=\\p{IsHangul})(?=[\\p{IsHangul}.,’])"), "\u2060")

/**
 * Whether the connection details show. They stay in sight beside the open strip, so its switch is
 * seen to work; a window without room for both shows them once the strip closes.
 */
fun showsStats(on: Boolean, streaming: Boolean, stripOpen: Boolean, windowWidthDp: Int): Boolean =
    on && streaming && (!stripOpen || windowWidthDp >= STATS_BESIDE_STRIP_DP)

/** The strip with its margin (396 dp), and the details with theirs. */
private const val STATS_BESIDE_STRIP_DP = 680

/** The nearest of the three priorities (8, 18 or 30 Mbps). */
fun nearestPriority(bitrateMbps: Int): Int =
    when {
        bitrateMbps < 13 -> 8
        bitrateMbps < 24 -> 18
        else -> 30
    }
