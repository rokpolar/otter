package com.rokpolar.otter.sidecar.diagnostics

import android.util.Log
import java.text.SimpleDateFormat
import java.util.ArrayDeque
import java.util.Date
import java.util.Locale

/**
 * The last connection events, kept in memory only, so a user can share them from Settings when
 * something goes wrong. Nothing leaves the tablet unless the user picks a share target.
 */
object Diagnostics {
    private const val CAPACITY = 200
    private val entries = ArrayDeque<String>(CAPACITY)
    private val clock = SimpleDateFormat("HH:mm:ss.SSS", Locale.US)

    fun info(tag: String, message: String) {
        Log.i(tag, message)
        add("I", tag, message)
    }

    fun warn(tag: String, message: String, error: Throwable? = null) {
        Log.w(tag, message, error)
        add(
            "W",
            tag,
            if (error == null) message else "$message: ${error.javaClass.simpleName}: ${error.message}",
        )
    }

    fun recent(): List<String> = synchronized(entries) { entries.toList() }

    internal fun clear() = synchronized(entries) { entries.clear() }

    private fun add(level: String, tag: String, message: String) {
        val line = "${synchronized(clock) { clock.format(Date()) }} $level $tag $message"
        synchronized(entries) {
            if (entries.size == CAPACITY) entries.removeFirst()
            entries.addLast(line)
        }
    }
}

/** Plain text for the share sheet: app, system, and connection facts plus [Diagnostics.recent]. */
object DiagnosticsReport {
    data class Facts(
        val appVersion: String,
        val android: String,
        val device: String,
        val screen: String,
        val settings: String,
        val lastHost: String?,
    )

    fun build(facts: Facts, events: List<String>): String = buildString {
        appendLine("Otter diagnostics")
        appendLine("App: ${facts.appVersion}")
        appendLine("Android: ${facts.android}")
        appendLine("Device: ${facts.device}")
        appendLine("Screen: ${facts.screen}")
        appendLine("Settings: ${facts.settings}")
        appendLine("Last connection: ${facts.lastHost ?: "none"}")
        appendLine()
        appendLine("Recent events (${events.size}):")
        if (events.isEmpty()) appendLine("none")
        events.forEach { appendLine(it) }
    }
}
