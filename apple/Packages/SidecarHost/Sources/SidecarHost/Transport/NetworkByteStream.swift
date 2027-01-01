import Foundation
import Network

/// Adapts an `NWConnection` (TCP, or TLS once W2 adds the pinned parameters) to `ByteStream`.
///
/// Network.framework is callback based; this class turns it into the blocking, deadline-bounded
/// calls the session threads use. At most one receive is outstanding, and its bytes wait in a
/// small inbox until a read takes them, so a read that times out or is cancelled loses nothing.
/// Sends are queued in the connection until `sendBufferLimit` bytes are unconfirmed; past that
/// a write waits for the stack to take some, and its deadline bounds that wait. The connection's
/// callbacks hold the stream weakly, so dropping it after `close()` frees it.
final class NetworkByteStream: ByteStream {
    static let defaultSendBufferLimit = 1 << 20
    private static let receiveChunk = 65536
    static let readAheadLimit = 65536

    private enum State {
        case connecting
        case ready
        case failed(Error)
        case closed
    }

    // Set during authentication, immutable after handoff.
    var features: UInt16 = 0
    let connection: NWConnection
    private let queue: DispatchQueue
    private let sendBufferLimit: Int
    private let condition = NSCondition()
    // Guarded by `condition`.
    private var state = State.connecting
    private var inbox = Data()
    private var receiving = false
    private var receivedEnd = false
    private var readingAhead = false
    private var unconfirmed = 0
    private var readyLocalEndpoint: ActiveLocalEndpoint?

    /// Wraps a connection that has not been started; `start()` starts it on a private queue.
    init(connection: NWConnection, sendBufferLimit: Int = defaultSendBufferLimit) {
        precondition(sendBufferLimit > 0)
        self.connection = connection
        self.sendBufferLimit = sendBufferLimit
        queue = DispatchQueue(label: "com.rokpolar.otter.network-stream", qos: .userInitiated)
    }

    deinit {
        connection.cancel()
    }

    /// Opens a connection and waits until it is ready. A peer that refuses or cannot be reached
    /// fails at once instead of waiting for the network to change, so the caller's retry policy
    /// decides when to try again.
    static func connect(
        to endpoint: NWEndpoint, using parameters: NWParameters = .tcp,
        deadline: TimeInterval?, isCancelled: () -> Bool = { false }
    ) throws -> NetworkByteStream {
        let stream = NetworkByteStream(connection: NWConnection(to: endpoint, using: parameters))
        stream.start()
        do {
            try stream.waitUntilReady(deadline: deadline, isCancelled: isCancelled)
        } catch {
            stream.close()
            throw error
        }
        return stream
    }

    func start() {
        connection.stateUpdateHandler = { [weak self] state in self?.connectionChanged(to: state) }
        connection.start(queue: queue)
    }

    func waitUntilReady(deadline: TimeInterval?, isCancelled: () -> Bool) throws {
        condition.lock()
        defer { condition.unlock() }
        try waitLocked(deadline: deadline, isCancelled: isCancelled) {
            if case .ready = state { return true }
            return false
        }
    }

    /// The local address and interface the connection was established on, or nil before it is
    /// ready. Kept from then on, because the path may drop its endpoint when the interface goes away.
    var localEndpoint: ActiveLocalEndpoint? {
        condition.lock()
        defer { condition.unlock() }
        return readyLocalEndpoint
    }

    var isFinished: Bool {
        condition.lock()
        defer { condition.unlock() }
        switch state {
        case .closed, .failed: return true
        case .connecting, .ready: return receivedEnd && inbox.isEmpty
        }
    }

    func read(maxLength: Int, deadline: TimeInterval?, isCancelled: () -> Bool) throws -> Data {
        precondition(maxLength > 0)
        condition.lock()
        defer { condition.unlock() }
        try waitLocked(deadline: deadline, isCancelled: isCancelled, failFirst: false) {
            if !inbox.isEmpty || receivedEnd { return true }
            receiveIfNeeded()
            return false
        }
        if inbox.isEmpty { return Data() }
        let count = min(maxLength, inbox.count)
        let chunk = inbox.prefix(count)
        inbox.removeFirst(count)
        refillInbox()
        return Data(chunk)
    }

    /// While true, a receive is always outstanding until `readAheadLimit` bytes wait, so the inbox
    /// fills without anyone reading. Turn it on once the stream is ready. Turning it off loses
    /// nothing: bytes read ahead, and those of the receive still outstanding, wait for later reads.
    var readsAhead: Bool {
        get { condition.withLock { readingAhead } }
        set {
            condition.withLock {
                readingAhead = newValue
                refillInbox()
            }
        }
    }

    /// True when received bytes wait for a read. Never blocks. Without `readsAhead`, bytes nobody
    /// has asked for yet don't show here.
    var hasPendingInput: Bool { condition.withLock { !inbox.isEmpty } }

    /// For tests: how many received bytes wait for a read; never more than `readAheadLimit`.
    var bufferedByteCount: Int { condition.withLock { inbox.count } }

    func write(_ data: Data, deadline: TimeInterval?, isCancelled: () -> Bool) throws -> Int {
        guard !data.isEmpty else { return 0 }
        condition.lock()
        do {
            try waitLocked(deadline: deadline, isCancelled: isCancelled) {
                unconfirmed < sendBufferLimit
            }
        } catch {
            condition.unlock()
            throw error
        }
        let count = min(data.count, sendBufferLimit - unconfirmed)
        unconfirmed += count
        condition.unlock()
        connection.send(
            content: Data(data.prefix(count)),
            completion: .contentProcessed { [weak self] error in self?.sent(count, error: error) })
        return count
    }

    /// Waits until the stack has taken every queued byte, so a final message (an auth `error`)
    /// is sent before `close()` cancels the connection.
    func flush(deadline: TimeInterval?) throws {
        condition.lock()
        defer { condition.unlock() }
        try waitLocked(deadline: deadline, isCancelled: { false }) { unconfirmed == 0 }
    }

    /// Include the final partial buffer in the write deadline, even on an idle desktop.
    func drain(progressTimeout: TimeInterval = 2) throws {
        condition.lock()
        defer { condition.unlock() }
        while unconfirmed > 0 {
            let previous = unconfirmed
            try waitLocked(deadline: ProcessInfo.processInfo.systemUptime + progressTimeout, isCancelled: { false }) {
                unconfirmed < previous
            }
        }
        if case .failed(let error) = state { throw error }
    }

    func close() {
        condition.lock()
        if case .closed = state {
            condition.unlock()
            return
        }
        state = .closed
        condition.broadcast()
        condition.unlock()
        connection.cancel()
    }

    // MARK: - Waiting

    /// Waits, with `condition` held, until `ready` returns true. Closing always wins; a failure
    /// wins too unless `failFirst` is false, which lets a read drain bytes that arrived first.
    /// `isCancelled` runs with the lock released so it may take other locks.
    private func waitLocked(
        deadline: TimeInterval?, isCancelled: () -> Bool, failFirst: Bool = true,
        until ready: () -> Bool
    ) throws {
        func isDone() throws -> Bool {
            if case .closed = state { throw ByteStreamError.closed }
            if failFirst, case .failed(let error) = state { throw error }
            if ready() { return true }
            if case .failed(let error) = state { throw error }
            return false
        }
        var idle = IdleWait()
        while try !isDone() {
            condition.unlock()
            let cancelled = isCancelled()
            condition.lock()
            if cancelled { throw CancellationError() }
            let now = ProcessInfo.processInfo.systemUptime
            if let deadline, now >= deadline { throw ByteStreamError.timedOut }
            // A callback may have run while the lock was released; its broadcast is already gone.
            if try isDone() { return }
            _ = condition.wait(until: Date(timeIntervalSinceNow: idle.next(until: deadline, now: now)))
        }
    }

    // MARK: - Callbacks (on `queue`)

    /// Called with `condition` held.
    private func receiveIfNeeded() {
        guard !receiving, !receivedEnd else { return }
        receiving = true
        // Only what fits, so the inbox never exceeds the limit. A read asks with an empty inbox and
        // `refillInbox` below the limit, so there is always room for a byte.
        let room = min(Self.receiveChunk, Self.readAheadLimit - inbox.count)
        connection.receive(minimumIncompleteLength: 1, maximumLength: room) {
            [weak self] data, _, isComplete, error in
            self?.received(data, isComplete: isComplete, error: error)
        }
    }

    /// Called with `condition` held.
    private func refillInbox() {
        guard readingAhead, inbox.count < Self.readAheadLimit, case .ready = state else { return }
        receiveIfNeeded()
    }

    private func received(_ data: Data?, isComplete: Bool, error: NWError?) {
        condition.lock()
        defer { condition.unlock() }
        receiving = false
        if let data { inbox.append(data) }
        if isComplete { receivedEnd = true }
        if let error { fail(error) }
        refillInbox()
        condition.broadcast()
    }

    private func sent(_ count: Int, error: NWError?) {
        condition.lock()
        defer { condition.unlock() }
        unconfirmed -= count
        if let error { fail(error) }
        condition.broadcast()
    }

    private func connectionChanged(to newState: NWConnection.State) {
        var local: ActiveLocalEndpoint?
        if case .ready = newState {
            local = connection.currentPath.flatMap { WifiListener.localEndpoint(of: $0) }
        }
        condition.lock()
        defer { condition.unlock() }
        switch newState {
        case .ready:
            if let local { readyLocalEndpoint = local }
            if case .connecting = state { state = .ready }
        case .waiting(let error), .failed(let error):
            fail(error)
            connection.cancel()
        case .cancelled:
            if case .closed = state {} else { fail(ByteStreamError.closed) }
        default:
            break
        }
        condition.broadcast()
    }

    /// Records the first failure; a stream closed by its owner stays `.closed`.
    private func fail(_ error: Error) {
        switch state {
        case .connecting, .ready: state = .failed(error)
        case .failed, .closed: break
        }
    }
}
