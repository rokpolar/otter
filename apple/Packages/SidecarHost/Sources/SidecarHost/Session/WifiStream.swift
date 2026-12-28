import Foundation

/// The reader and timer share only telemetry. Neither holds this lock during socket I/O.
final class WifiHealth {
    private let lock = NSLock()
    private let features: UInt16
    private var pending: [WifiContract.Ping] = []
    private var sequence: UInt32 = 0
    private var lastReply: TimeInterval
    private var lastPing: TimeInterval
    private var slow = false
    private var queueAge = 0.0
    private var badWindows = 0

    init(features: UInt16, now: TimeInterval = ProcessInfo.processInfo.systemUptime) {
        self.features = features
        lastReply = now
        lastPing = now
    }

    enum Tick: Equatable {
        case idle, lost, ping(Data)
    }

    func tick(now: TimeInterval) -> Tick {
        lock.withLock {
            guard features & WifiContract.featureHeartbeat != 0 else { return .idle }
            guard now - lastReply < 6 else { return .lost }
            guard now - lastPing >= 2 else { return .idle }
            lastPing = now
            sequence &+= 1
            let ping = WifiContract.Ping(seq: sequence, timeMicros: UInt64(now * 1e6))
            pending.append(ping)
            if pending.count > 3 { pending.removeFirst() }
            return .ping(WifiContract.serialize(ping))
        }
    }

    func echo(_ body: Data) -> Data? {
        guard features & WifiContract.featureHeartbeat != 0, body.count >= 12 else { return nil }
        return body.prefix(12)
    }

    func reply(_ body: Data, now: TimeInterval) -> Double? {
        lock.withLock {
            guard let ping = WifiContract.parsePing(body), let index = pending.firstIndex(of: ping) else { return nil }
            pending.remove(at: index)
            lastReply = now
            let ms = now * 1000 - Double(ping.timeMicros) / 1000
            if ms > 200 { slow = true }
            return ms
        }
    }

    func report(_ body: Data) {
        guard features & WifiContract.featureRecvReport != 0,
            let report = WifiContract.parseRecvReport(body) else { return }
        lock.withLock {
            if report.decoderBacklog >= 5 { slow = true }
        }
        DiagnosticsLog.shared.add("Wi-Fi \(report)")
    }

    func queued(seconds: Double) {
        lock.withLock { queueAge = max(queueAge, seconds) }
    }

    /// Three consecutive two-second windows. Keep the action available until reconnect.
    func congested(_ window: FrameTransmissionGate.WindowReport) -> Bool {
        lock.withLock {
            let drops = window.skipped >= 3 && window.skipped * 10 >= window.captured
            let pressure = slow || drops || queueAge >= 0.1 || window.avgWriteMs > 40 || window.maxWriteMs > 300
            DiagnosticsLog.shared.add(String(format: "Wi-Fi queue %.1f ms, write %.1f ms, skipped %d",
                queueAge * 1000, window.avgWriteMs, window.skipped))
            slow = false
            queueAge = 0
            if badWindows < 3 { badWindows = pressure ? badWindows + 1 : 0 }
            return badWindows == 3
        }
    }
}

/// A single FIFO for complete packets. Admission is synchronous so the dispatch queue itself
/// cannot accumulate frames. A dropped reference invalidates only frames *after* the gap.
final class WifiWriter {
    private let output: ByteStream
    private let gate: FrameTransmissionGate
    private let queue = DispatchQueue(label: "com.rokpolar.otter.wifi.writer", qos: .userInitiated)
    private let lock = NSLock()
    private static let maxConfigBytes = 14 + 2 * Int(UInt16.max)
    private var count = 0
    private var needsIDR = true
    private var failed = false
    private var capsSent = false  // Only touched on `queue`.
    let health: WifiHealth

    init(output: ByteStream, gate: FrameTransmissionGate, features: UInt16) {
        self.output = output
        self.gate = gate
        health = WifiHealth(features: features)
    }

    private func write(_ block: () throws -> Void) {
        guard !failed else { return }
        do {
            try block()
            try (output as? NetworkByteStream)?.drain()
        } catch {
            failed = true
            DiagnosticsLog.shared.add("Wi-Fi write failed: \(error)")
            output.close()
        }
    }

    /// Keep the loss watchdog independent of a slow but progressing frame. At most three
    /// probes can accumulate before the watchdog closes the socket.
    func heartbeat(now: TimeInterval) {
        switch health.tick(now: now) {
        case .idle: break
        case .lost:
            DiagnosticsLog.shared.add("Wi-Fi heartbeat timed out")
            output.close()
        case .ping(let body):
            queue.async { [self] in
                write { try writePacket(type: .ping, body: body, to: output, progressTimeout: 2) }
            }
        }
    }

    func control(_ type: PacketType, _ body: Data) {
        // Backpressure the single reader instead of queueing unbounded PONGs.
        queue.sync {
            write { try writePacket(type: type, body: body, to: output, progressTimeout: 2) }
        }
    }

    func frame(_ data: Data, idr: Bool, config: Data?, caps: Data, force: () -> Void, retry: @escaping () -> Void) {
        lock.lock()
        defer { lock.unlock() }
        guard count < 2, data.count <= 4 * 1024 * 1024,
            !needsIDR || (idr && config != nil), (config?.count ?? 0) <= Self.maxConfigBytes
        else {
            needsIDR = true
            gate.dropEncoded()
            force()
            return
        }
        let header = needsIDR ? config : nil
        needsIDR = false
        let queued = ProcessInfo.processInfo.systemUptime
        if count == 0 { _ = gate.beginWrite(now: queued) }
        count += 1
        queue.async { [self] in
            let start = ProcessInfo.processInfo.systemUptime
            health.queued(seconds: start - queued)
            write {
                if let header {
                    // Once per session, before the first CONFIG (docs/PROTOCOL.md).
                    if !capsSent { try writePacket(type: .caps, body: caps, to: output, progressTimeout: 2) }
                    capsSent = true
                    try writePacket(type: .config, body: header, to: output, progressTimeout: 2)
                }
                try writePacket(payload: data, to: output, progressTimeout: 2)
            }
            if !failed { _ = gate.recordWriteSuccess(wireBytes: data.count + 4, startedAt: start) }
            let resume = lock.withLock {
                count -= 1
                return count == 0 && gate.finishWrite()
            }
            if resume && !failed { retry() }
        }
    }

    func finish() { queue.sync {} }
}
