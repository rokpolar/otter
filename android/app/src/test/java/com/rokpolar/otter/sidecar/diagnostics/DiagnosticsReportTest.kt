package com.rokpolar.otter.sidecar.diagnostics

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DiagnosticsReportTest {
    private val facts =
        DiagnosticsReport.Facts(
            appVersion = "1.1.0 (2)",
            android = "16 (API 36)",
            device = "LENOVO TB710FU",
            screen = "3200x2000 @ 320 dpi",
            settings = "resolution=native fps=60",
            lastHost = null,
        )

    @Test
    fun reportListsFactsThenEventsInOrder() {
        val report =
            DiagnosticsReport.build(
                facts,
                listOf("12:00:00.000 I a first", "12:00:01.000 W b second"),
            )
        val lines = report.lines()
        assertEquals("Otter diagnostics", lines[0])
        assertTrue(report.contains("Device: LENOVO TB710FU"))
        assertTrue(report.contains("Last connection: none"))
        assertTrue(
            lines.indexOf("12:00:00.000 I a first") < lines.indexOf("12:00:01.000 W b second")
        )
    }

    @Test
    fun emptyLogSaysSo() {
        assertTrue(
            DiagnosticsReport.build(facts, emptyList()).contains("Recent events (0):\nnone")
        )
    }
}
