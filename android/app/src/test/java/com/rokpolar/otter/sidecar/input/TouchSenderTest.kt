package com.rokpolar.otter.sidecar.input

import com.rokpolar.otter.sidecar.protocol.ProtocolReader
import com.rokpolar.otter.sidecar.protocol.TouchAction
import com.rokpolar.otter.sidecar.protocol.TouchTool
import java.io.ByteArrayOutputStream
import java.io.OutputStream
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TouchSenderTest {
    @Test
    fun stalledTransportPreservesPenSamples() {
        val entered = CountDownLatch(1)
        val resume = CountDownLatch(1)
        val done = CountDownLatch(102)
        val bytes = ByteArrayOutputStream()
        val output =
            object : OutputStream() {
                override fun write(value: Int) {
                    entered.countDown()
                    check(resume.await(5, TimeUnit.SECONDS))
                    bytes.write(value)
                }

                override fun flush() {
                    done.countDown()
                }
            }
        val sender = TouchSender(output)
        try {
            sender.send(TouchAction.DOWN, TouchTool.STYLUS, 0f, 0f, 1f)
            assertTrue(entered.await(5, TimeUnit.SECONDS))
            repeat(100) { sender.send(TouchAction.MOVE, TouchTool.STYLUS, it / 99f, 0f, 1f) }
            sender.send(TouchAction.UP, TouchTool.STYLUS, 1f, 0f, 0f)
            resume.countDown()
            assertTrue(done.await(5, TimeUnit.SECONDS))
            val reader = ProtocolReader(bytes.toByteArray().inputStream())
            val actions =
                (0 until 102).map {
                    val packet = requireNotNull(reader.readPacket())
                    packet.buffer[packet.bodyOffset].toInt()
                }
            assertEquals(TouchAction.DOWN, actions.first())
            assertEquals(List(100) { TouchAction.MOVE }, actions.subList(1, 101))
            assertEquals(TouchAction.UP, actions.last())
            assertNull(reader.readPacket())
        } finally {
            resume.countDown()
            sender.stop()
        }
    }

    @Test
    fun overflowClosesTheWholeConnection() {
        val entered = CountDownLatch(1)
        val resume = CountDownLatch(1)
        val failed = CountDownLatch(1)
        val output =
            object : OutputStream() {
                override fun write(value: Int) {
                    entered.countDown()
                    check(resume.await(5, TimeUnit.SECONDS))
                }
            }
        val sender = TouchSender(output, onFailure = { failed.countDown() })
        try {
            sender.send(TouchAction.DOWN, TouchTool.STYLUS, 0f, 0f, 1f)
            assertTrue(entered.await(5, TimeUnit.SECONDS))
            repeat(300) { sender.send(TouchAction.MOVE, TouchTool.STYLUS, 0f, 0f, 1f) }
            assertTrue(failed.await(5, TimeUnit.SECONDS))
        } finally {
            resume.countDown()
            sender.stop()
        }
    }

    @Test
    fun stalledTransportCoalescesMotionButKeepsButtonRelease() {
        val entered = CountDownLatch(1)
        val resume = CountDownLatch(1)
        val done = CountDownLatch(3)
        val bytes = ByteArrayOutputStream()
        val output =
            object : OutputStream() {
                override fun write(value: Int) {
                    entered.countDown()
                    check(resume.await(5, TimeUnit.SECONDS))
                    bytes.write(value)
                }

                override fun flush() {
                    done.countDown()
                }
            }
        val sender = TouchSender(output)
        try {
            sender.send(TouchAction.DOWN, TouchTool.FINGER, 0f, 0f, 1f)
            assertTrue(entered.await(5, TimeUnit.SECONDS))
            repeat(1000) { sender.send(TouchAction.MOVE, TouchTool.FINGER, it / 999f, 0f, 1f) }
            sender.send(TouchAction.UP, TouchTool.FINGER, 1f, 0f, 0f)
            resume.countDown()
            assertTrue(done.await(5, TimeUnit.SECONDS))
            val reader = ProtocolReader(bytes.toByteArray().inputStream())
            val actions =
                (0..2).map {
                    val packet = requireNotNull(reader.readPacket())
                    packet.buffer[packet.bodyOffset].toInt()
                }
            assertEquals(listOf(TouchAction.DOWN, TouchAction.MOVE, TouchAction.UP), actions)
            assertNull(reader.readPacket())
        } finally {
            resume.countDown()
            sender.stop()
        }
    }
}
