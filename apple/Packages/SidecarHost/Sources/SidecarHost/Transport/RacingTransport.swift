import Foundation

/// A USB mode while Wi-Fi sharing is on: waits for the USB tablet and for a paired Wi-Fi tablet
/// at the same time. The first link to connect wins and the other wait is cancelled; a Wi-Fi
/// stream that arrives after USB won is released, so that tablet gets `busy` and retries later.
///
/// This is not a live handover: a session uses one link from HELLO to teardown.
final class RacingTransport: StreamTransport {
    private let usb: any StreamTransport
    private let usbMode: TransportMode
    private let wifi: any StreamTransport
    private let lock = NSLock()
    private var winner: (transport: any StreamTransport, link: TransportMode)?

    convenience init(usb: any StreamTransport, usbMode: TransportMode, wifi: WifiListener) {
        self.init(usb: usb, usbMode: usbMode, wifiTransport: WifiTransport(listener: wifi))
    }

    init(usb: any StreamTransport, usbMode: TransportMode, wifiTransport: any StreamTransport) {
        self.usb = usb
        self.usbMode = usbMode
        self.wifi = wifiTransport
    }

    /// Returns the first stream. A USB failure (no device, several devices) ends the wait with
    /// that error, as in a plain USB mode; the session then retries both.
    func connect(timeout: TimeInterval) throws -> any ByteStream {
        let condition = NSCondition()
        var usbResult: Result<any ByteStream, Error>?
        var wifiResult: Result<any ByteStream, Error>?
        Thread.detachNewThread { [usb] in
            let result = Result { try usb.connect(timeout: timeout) }
            condition.withLock {
                usbResult = result
                condition.broadcast()
            }
        }
        Thread.detachNewThread { [wifi] in
            let result = Result { try wifi.connect(timeout: timeout) }
            condition.withLock {
                wifiResult = result
                condition.broadcast()
            }
        }
        condition.lock()
        while true {
            if case .success = usbResult { break }
            if case .success = wifiResult { break }
            if case .failure = usbResult { break }
            condition.wait()
        }
        let usbOutcome = usbResult
        let wifiOutcome = wifiResult
        condition.unlock()

        if case .success(let stream)? = usbOutcome {
            wifi.close()
            lock.withLock { winner = (usb, usbMode) }
            return stream
        }
        if case .success(let stream)? = wifiOutcome {
            usb.close()
            lock.withLock { winner = (wifi, .wifi) }
            return stream
        }
        wifi.close()
        if case .failure(let error)? = usbOutcome { throw error }
        throw CancellationError()
    }

    func verifySession() throws {
        guard let current = lock.withLock({ winner?.transport }) else { throw CancellationError() }
        try current.verifySession()
    }

    func close() {
        usb.close()
        wifi.close()
    }

    func usbLinkInfo() -> USBLinkInfo? { lock.withLock { winner?.transport }?.usbLinkInfo() }

    var connectedLink: TransportMode? { lock.withLock { winner?.link } }

    var tabletName: String? { lock.withLock { winner?.transport }?.tabletName }
}
