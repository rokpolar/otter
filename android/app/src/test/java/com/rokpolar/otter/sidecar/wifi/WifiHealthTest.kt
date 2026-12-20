package com.rokpolar.otter.sidecar.wifi

import com.rokpolar.otter.sidecar.input.TouchSender
import com.rokpolar.otter.sidecar.protocol.PacketType
import com.rokpolar.otter.sidecar.protocol.ProtocolReader
import com.rokpolar.otter.sidecar.protocol.TouchAction
import com.rokpolar.otter.sidecar.protocol.TouchTool
import java.io.ByteArrayOutputStream
import java.io.OutputStream
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread
import org.junit.Assert.*
import org.junit.Test

class WifiHealthTest {
    @Test
    fun optionalControlsAreIndependentAndOnlyOutstandingEchoesCount() {
        for (features in 0..3) {
            val health = WifiHealth(features, 0)
            val packets = mutableMapOf<Int, ByteArray>()
            val send = { type: Int, bytes: ByteArray -> packets[type] = bytes }
            health.frame(42, 90)
            assertTrue(health.tick(1_999_999, 0, 1, send))
            assertTrue(packets.isEmpty())
            assertTrue(health.tick(2_000_000, 0, 1, send))
            val ping = WifiContract.Ping(1, 2_000_000).serialize()
            health.receive(WifiContract.PING, ping + 0, 2_001_000, send)
            assertEquals(features and 1 != 0, packets.containsKey(WifiContract.PING))
            assertEquals(features and 1 != 0, packets.containsKey(WifiContract.PONG))
            assertEquals(features and 2 != 0, packets.containsKey(WifiContract.RECV_REPORT))
            packets[WifiContract.RECV_REPORT]?.let {
                assertEquals(WifiContract.RecvReport(42, 1, 0, 90, 1, 2000), WifiContract.RecvReport.parse(it))
            }
            if (features and 1 != 0) {
                assertArrayEquals(ping, packets[WifiContract.PONG])
                assertNull(health.receive(WifiContract.PONG, ByteArray(12), 2_004_000, send))
                assertEquals(5000L, health.receive(WifiContract.PONG, ping, 2_005_000, send))
                assertNull(health.receive(WifiContract.PONG, ping, 3_000_000, send))
                assertTrue(health.tick(8_004_999, 1, 0, send))
                assertFalse(health.tick(8_005_000, 1, 0, send))
            } else assertTrue(health.tick(10_000_000, 1, 0, send))
        }
    }

    @Test
    fun congestionRequiresThreeConsecutiveWindowsAndSuggestsOnlyOnce() {
        val health = WifiHealth(WifiContract.FEATURE_RECV_REPORT, 0)
        for ((index, backlog) in listOf(5, 0, 6, 6, 6, 6).withIndex()) {
            assertTrue(health.tick((index + 1) * 2_000_000L, 0, backlog) { _, _ -> })
            assertEquals(index == 4, health.shouldSuggest())
        }
    }

    @Test
    fun simultaneousTouchPingAndReportRemainWhole() {
        val done = CountDownLatch(90)
        val output = object : ByteArrayOutputStream() {
            override fun flush() = done.countDown()
        }
        val sender = TouchSender(output)
        try {
            listOf(
                thread { repeat(30) { sender.send(TouchAction.DOWN, TouchTool.FINGER, 0f, 0f, 1f) } },
                thread { repeat(30) { sender.sendControl(WifiContract.PING, ByteArray(12)) } },
                thread { repeat(30) { sender.sendControl(WifiContract.RECV_REPORT, ByteArray(24)) } },
            ).forEach { it.join() }
            assertTrue(done.await(3, TimeUnit.SECONDS))
            val reader = ProtocolReader(output.toByteArray().inputStream())
            val packets = generateSequence { reader.readPacket()?.type }.toList()
            assertEquals(mapOf(PacketType.TOUCH to 30, WifiContract.PING to 30, WifiContract.RECV_REPORT to 30),
                packets.groupingBy { it }.eachCount())
        } finally {
            sender.stop()
        }
    }

    @Test
    fun stalledWriteAbortsAndUnblocksWriter() {
        val closed = CountDownLatch(1)
        val failed = CountDownLatch(1)
        val sink = object : OutputStream() {
            override fun write(b: Int) {
                closed.await()
                throw java.io.IOException("closed")
            }
        }
        val sender = TouchSender(DeadlineOutput(sink) { closed.countDown() }) { failed.countDown() }
        try {
            sender.sendControl(WifiContract.PING, ByteArray(12))
            assertFalse(closed.await(1500, TimeUnit.MILLISECONDS))
            assertTrue(failed.await(2, TimeUnit.SECONDS))
        } finally {
            sender.stop()
        }
    }
}
