import Foundation

/// `StreamSession`'s transport in Wi-Fi mode: waits for the listener to authenticate a tablet,
/// then hands over its stream. The proof has already been checked by the time `connect`
/// returns, so `verifySession` has nothing left to do.
final class WifiTransport: StreamTransport {
    private let listener: WifiListener
    private let lock = NSLock()
    private var cancelled = false
    private var session: WifiListener.Session?

    init(listener: WifiListener) {
        self.listener = listener
    }

    private var isCancelled: Bool { lock.withLock { cancelled } }

    /// Waits as long as this transport is open: unlike USB there is no device to search for, so
    /// `timeout` does not apply. While waiting, the listener may grant its slot to a tablet.
    func connect(timeout: TimeInterval) throws -> any ByteStream {
        let next = try listener.nextSession(isCancelled: { self.isCancelled })
        let keep = lock.withLock { () -> Bool in
            guard !cancelled else { return false }
            session = next
            return true
        }
        guard keep else {
            listener.release(next)
            throw CancellationError()
        }
        return next.stream
    }

    func verifySession() throws {}

    func close() {
        let active = lock.withLock { () -> WifiListener.Session? in
            cancelled = true
            defer { session = nil }
            return session
        }
        if let active { listener.release(active) }
    }

    func usbLinkInfo() -> USBLinkInfo? { nil }

    var peerLabel: String? { lock.withLock { session?.label } }

    var tabletName: String? { peerLabel }
}
