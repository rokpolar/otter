import Foundation

/// Thread-safe monitor coordinating single-frame-in-flight backpressure, capture retries,
/// stall detection, and rolling 2-second throughput/write-time metrics.
final class FrameTransmissionGate {
    struct WindowReport {
        let elapsed: TimeInterval
        let captured: Int
        let sent: Int
        let skipped: Int
        let avgWriteMs: Double
        let maxWriteMs: Double
        let measuredFps: Int
        let transferMbps: Double
    }

    enum PollOutcome {
        case waitingForFirstFrame(timedOut: Bool)
        case stalled
        case idle
        case report(WindowReport)
    }

    private let lock = NSLock()
    private var didSendFirstFrame = false
    private var framesSent = 0
    private var bytesSent = 0
    private var totalDropped = 0
    private var framesCaptured = 0
    private var windowDropped = 0
    private var writeSeconds = 0.0
    private var slowestWrite = 0.0
    private var lastStatsTime = ProcessInfo.processInfo.systemUptime
    private var writeStartedAt: TimeInterval?
    private var needsCaptureRetry = false

    var framesDropped: Int {
        lock.lock()
        defer { lock.unlock() }
        return totalDropped
    }

    func resetForNewSession() {
        lock.lock()
        defer { lock.unlock() }
        didSendFirstFrame = false
        framesSent = 0
        bytesSent = 0
        totalDropped = 0
        framesCaptured = 0
        windowDropped = 0
        writeSeconds = 0
        slowestWrite = 0
        writeStartedAt = nil
        needsCaptureRetry = false
    }

    func dropEncoded() {
        lock.withLock {
            totalDropped += 1
            windowDropped += 1
        }
    }

    func startStreamingClock(now: TimeInterval = ProcessInfo.processInfo.systemUptime) {
        lock.lock()
        lastStatsTime = now
        lock.unlock()
    }

    func recordCapturedSample(isRetry: Bool) {
        guard !isRetry else { return }
        lock.lock()
        framesCaptured += 1
        lock.unlock()
    }

    /// True if the encoder may accept a frame right now; false if a write is still in flight.
    func canAcceptCaptureFrame() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard writeStartedAt != nil else { return true }
        if needsCaptureRetry {
            totalDropped += 1
            windowDropped += 1
        }
        needsCaptureRetry = true
        return false
    }

    /// Marks a wire write as started, or drops the encoded frame if another write is in flight.
    func beginWrite(now: TimeInterval = ProcessInfo.processInfo.systemUptime) -> TimeInterval? {
        lock.lock()
        defer { lock.unlock() }
        if writeStartedAt != nil {
            totalDropped += 1
            windowDropped += 1
            return nil
        }
        writeStartedAt = now
        return now
    }

    /// Records a successful wire write and returns whether this was the session's first frame.
    func recordWriteSuccess(
        wireBytes: Int,
        startedAt: TimeInterval,
        now: TimeInterval = ProcessInfo.processInfo.systemUptime
    ) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        let isFirst = !didSendFirstFrame
        didSendFirstFrame = true
        framesSent += 1
        bytesSent += wireBytes
        let duration = now - startedAt
        writeSeconds += duration
        slowestWrite = max(slowestWrite, duration)
        return isFirst
    }

    /// Clears the in-flight write marker and returns true if capture has a pending frame to retry.
    func finishWrite() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        writeStartedAt = nil
        let shouldRetry = needsCaptureRetry
        needsCaptureRetry = false
        return shouldRetry
    }

    func clearInFlightState() {
        lock.lock()
        writeStartedAt = nil
        needsCaptureRetry = false
        lock.unlock()
    }

    func poll(
        firstFrameDeadline: TimeInterval,
        announcedStreaming: Bool,
        now: TimeInterval = ProcessInfo.processInfo.systemUptime
    ) -> PollOutcome {
        lock.lock()
        defer { lock.unlock() }

        if let started = writeStartedAt, now - started > 10 {
            return .stalled
        }
        if !didSendFirstFrame {
            return .waitingForFirstFrame(timedOut: now >= firstFrameDeadline)
        }

        let elapsed = max(now - lastStatsTime, 0.001)
        guard !announcedStreaming || elapsed >= 2 else {
            return .idle
        }

        let report = WindowReport(
            elapsed: elapsed,
            captured: framesCaptured,
            sent: framesSent,
            skipped: windowDropped,
            avgWriteMs: framesSent > 0 ? writeSeconds * 1000 / Double(framesSent) : 0,
            maxWriteMs: slowestWrite * 1000,
            measuredFps: Int(Double(framesSent) / elapsed),
            transferMbps: Double(bytesSent) * 8 / elapsed / 1_000_000
        )
        framesSent = 0
        bytesSent = 0
        framesCaptured = 0
        windowDropped = 0
        writeSeconds = 0
        slowestWrite = 0
        lastStatsTime = now
        return .report(report)
    }
}
