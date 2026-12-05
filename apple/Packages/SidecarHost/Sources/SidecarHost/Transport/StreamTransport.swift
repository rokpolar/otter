import Foundation

/// Strategy contract for connecting to the Android receiver over ADB loopback or AOA USB.
protocol StreamTransport: AnyObject {
    func connect(timeout: TimeInterval) throws -> (InputStream, OutputStream)
    /// Called after HELLO, before any screen or input: throws unless the app holding this
    /// session is the one Otter expects.
    func verifySession() throws
    func close()
    func usbLinkInfo() -> USBLinkInfo?
}

extension TransportMode {
    func makeTransport() -> any StreamTransport {
        switch self {
        case .adb: return AdbTransport()
        case .aoa: return AoaTransport()
        }
    }

    /// How long to wait for HELLO once the USB link is open. Over AOA, Android starts Otter only
    /// after the user answers the accessory prompt or the app chooser, which often takes longer
    /// than a few seconds. Giving up then closed and reopened the accessory, and the reconnect took
    /// 6.7 s after the user chose Otter (TB710FU replug, 2026-12-04). Over ADB the app is already
    /// listening, so a silent peer means a stuck connection and a short wait is right. A cable
    /// pulled during the wait still ends the attempt at once: the read sees end of stream.
    var helloTimeout: TimeInterval {
        switch self {
        case .adb: return 6
        case .aoa: return 60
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
        case .deviceNotFound: return L("Couldn't find an Android tablet. Check that USB debugging is allowed.")
        case .multipleDevices:
            return L("More than one Android device is connected. Connect only the tablet you want to use.")
        case .untrustedReceiver:
            return L("Another app on the tablet is using Otter's connection. Close it, then open Otter's sidecar screen.")
        case .accessoryNotFound:
            return L("Couldn't find an Android tablet for AOA. Reconnect the cable. If the Mac asks whether to allow the accessory, choose Allow, then allow the tablet's USB accessory request.")
        }
    }
}
