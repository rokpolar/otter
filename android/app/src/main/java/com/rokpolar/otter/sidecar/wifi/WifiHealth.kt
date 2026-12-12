package com.rokpolar.otter.sidecar.wifi

import java.io.OutputStream
import java.util.concurrent.ScheduledThreadPoolExecutor
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/** One connection, monotonic microseconds. Only an exact, outstanding echo proves both paths. */
internal class WifiHealth(private val features: Int, start: Long) {
    private val outstanding = ArrayDeque<WifiContract.Ping>()
    private var lastReply = start
    private var lastTick = start
    private var slowReply = false
    private var slowWindows = 0
    private var suggested = false
    private var seq = 0L
    private var received = 0L
    private var bytes = 0L
    private var pts = 0L
    private val heartbeat = features and WifiContract.FEATURE_HEARTBEAT != 0

    @Synchronized
    fun frame(time: Long, size: Int) {
        received++
        bytes += size
        pts = time
    }

    @Synchronized
    fun tick(now: Long, decoded: Long, backlog: Int, send: (Int, ByteArray) -> Unit): Boolean {
        if (heartbeat && now - lastReply >= 6_000_000) return false
        val elapsed = now - lastTick
        if (elapsed < 2_000_000) return true
        lastTick = now
        slowWindows = if (slowReply || backlog >= 5) slowWindows + 1 else 0
        slowReply = false
        if (heartbeat) {
            val ping = WifiContract.Ping(++seq and 0xffffffffL, now)
            outstanding.addLast(ping)
            if (outstanding.size > 3) outstanding.removeFirst()
            send(WifiContract.PING, ping.serialize())
        }
        if (features and WifiContract.FEATURE_RECV_REPORT != 0) {
            val report = WifiContract.RecvReport(pts, received, decoded, bytes, backlog, (elapsed / 1000).toInt())
            send(WifiContract.RECV_REPORT, report.serialize())
        }
        return true
    }

    @Synchronized
    fun shouldSuggest(): Boolean {
        if (suggested || slowWindows < 3) return false
        suggested = true
        return true
    }

    @Synchronized
    fun receive(type: Int, body: ByteArray, now: Long, send: (Int, ByteArray) -> Unit): Long? {
        if (!heartbeat) return null
        val ping = WifiContract.Ping.parse(body) ?: return null
        if (type == WifiContract.PING) send(WifiContract.PONG, ping.serialize())
        if (type != WifiContract.PONG || !outstanding.remove(ping)) return null
        lastReply = now
        val rtt = now - ping.timeMicros
        if (rtt > 200_000) slowReply = true
        return rtt
    }
}

/** Auth and tablet packets are small. Bound each blocking TLS write and flush independently.
 * Abort the underlying TCP socket so TLS shutdown cannot wait behind the blocked writer.
 */
internal class DeadlineOutput(private val sink: OutputStream, private val abort: () -> Unit) : OutputStream() {
    private inline fun timed(block: () -> Unit) {
        val active = AtomicBoolean(true)
        val timeout = timer.schedule({ if (active.getAndSet(false)) abort() }, 2, TimeUnit.SECONDS)
        try {
            block()
        } finally {
            active.set(false)
            timeout.cancel(false)
        }
    }

    override fun write(b: Int) = timed { sink.write(b) }
    override fun write(b: ByteArray, off: Int, len: Int) = timed { sink.write(b, off, len) }
    override fun flush() = timed { sink.flush() }
    override fun close() = sink.close()

    private companion object {
        val timer = ScheduledThreadPoolExecutor(1) { Thread(it, "OtterWriteDeadline").apply { isDaemon = true } }
            .apply { removeOnCancelPolicy = true }
    }
}
