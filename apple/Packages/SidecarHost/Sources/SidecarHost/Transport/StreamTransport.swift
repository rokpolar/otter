import Foundation

/// Strategy contract for connecting to the Android receiver over ADB loopback or AOA USB.
/// Every transport hands the session a `ByteStream`, so the protocol code does not depend on
/// what carries the bytes (Wi-Fi adds a `NetworkByteStream`-backed transport in W2).
protocol StreamTransport: AnyObject {
    func connect(timeout: TimeInterval) throws -> any ByteStream
    /// Called after HELLO, before any screen or input: throws unless the app holding this
    /// session is the one Otter expects.
    func verifySession() throws
    func close()
    func usbLinkInfo() -> USBLinkInfo?
    /// The link that connected, when it can differ from the selected mode (`RacingTransport`).
    var connectedLink: TransportMode? { get }
    /// Human-readable name of the connected tablet, when the transport can identify it.
    var tabletName: String? { get }
}

extension StreamTransport {
    var connectedLink: TransportMode? { nil }
    var tabletName: String? { nil }
}

extension TransportMode {
    /// Wi-Fi uses the app's listener; without one (sharing off or no identity) the session
    /// waits on `IdleTransport` until settings change and the session restarts.
    ///
    /// In a USB mode with Wi-Fi sharing on, the session waits for the USB tablet and a paired
    /// Wi-Fi tablet at once, so a tablet provisioned over USB can reconnect over Wi-Fi as soon as
    /// the cable is unplugged.
    func makeTransport(wifi: WifiListener?) -> any StreamTransport {
        switch self {
        case .adb: return wifi.map { RacingTransport(usb: AdbTransport(), usbMode: self, wifi: $0) } ?? AdbTransport()
        case .aoa: return wifi.map { RacingTransport(usb: AoaTransport(), usbMode: self, wifi: $0) } ?? AoaTransport()
        case .wifi: return wifi.map { WifiTransport(listener: $0) } ?? IdleTransport()
        }
    }

    /// How long to wait for HELLO once the USB link is open. Over AOA, Android starts Otter only
    /// after the user answers the accessory prompt or the app chooser, which often takes longer
    /// than a few seconds. Giving up then closed and reopened the accessory, and the reconnect took
    /// 6.7 s after the user chose Otter (TB710FU replug, 2026-12-04). Over ADB the app is already
    /// listening, so a silent peer means a stuck connection and a short wait is right. Once HELLO
    /// has started, both give it 5 s to finish. A USB disconnect that the driver reports ends the
    /// wait promptly; the AOA reader retries through read timeouts and empty reads, so a link that
    /// goes silent without an error waits out the full time (sleep and wake are untested).
    var helloTimeout: HelloTimeout {
        switch self {
        case .adb: return HelloTimeout(firstByte: 6, rest: 5)
        case .aoa: return HelloTimeout(firstByte: 60, rest: 5)
        // The tablet sends HELLO right after session_ready.
        case .wifi: return HelloTimeout(firstByte: 10, rest: 5)
        }
    }
}

enum TransportError: Error, LocalizedError {
    case deviceNotFound
    case accessoryNotFound
    case multipleDevices
    case untrustedReceiver

    var errorDescription: String? {
        switch self {
        case .deviceNotFound: return L("Couldn't find an Android tablet.\nCheck that USB debugging is allowed.")
        case .multipleDevices:
            return L("More than one Android device is connected. Connect only the tablet you want to use.")
        case .untrustedReceiver:
            return L("Another app on the tablet is using Otter's connection. Close it, then open Otter's sidecar screen.")
        case .accessoryNotFound:
            return L("Couldn't find a tablet. Plug the cable in again and allow the requests on the Mac and the tablet.")
        }
    }
}

/// Waits until closed: Wi-Fi mode with sharing off has nothing to connect to.
final class IdleTransport: StreamTransport {
    private let closed = DispatchSemaphore(value: 0)

    func connect(timeout: TimeInterval) throws -> any ByteStream {
        closed.wait()
        closed.signal()
        throw CancellationError()
    }

    func verifySession() throws {}
    func close() { closed.signal() }
    func usbLinkInfo() -> USBLinkInfo? { nil }
}
