import Darwin
import Foundation

protocol StreamTransport: AnyObject {
    func connect(timeout: TimeInterval) throws -> (InputStream, OutputStream)
    /// Called after HELLO, before any screen or input: throws unless the app holding this
    /// session is the one Otter expects.
    func verifySession() throws
    func close()
    func usbLinkInfo() -> USBLinkInfo?
}

final class AdbTransport: StreamTransport {
    /// The tablet's StreamServer port. The Mac side asks adb for any free port (`tcp:0`), as the
    /// Python host does, so another program holding 27183 on the Mac cannot block the session.
    static let tabletPort: Int = 27183
    private let adbPath: String
    private let lock = NSLock()
    private var socketPair: (InputStream, OutputStream)?
    /// Mac-side port of the active `adb forward`, nil when no forward is set up.
    private var forwardPort: Int?
    private var cancelled = false

    private var isCancelled: Bool {
        lock.lock()
        defer { lock.unlock() }
        return cancelled
    }

    init(adbPath: String = AdbLocator.path()) {
        self.adbPath = adbPath
    }

    /// The USB tablet chosen for this session. Every adb call targets it with `-s` so a second
    /// device, an emulator or a network adb target can never receive the forward.
    private var serial: String?

    /// Runs adb and returns its exit status and output, or -1 when it could not start.
    ///
    /// The pool matters: Foundation autoreleases the pipe's file handles, and the session thread
    /// that polls adb every second has no pool of its own, so without one each call left a pipe
    /// open until the process hit its file limit and adb could no longer start (about 3 hours).
    static func run(adbPath: String, _ args: [String]) -> (status: Int32, output: String) {
        autoreleasepool {
            let process = Process()
            process.executableURL = URL(fileURLWithPath: adbPath)
            process.arguments = args
            let pipe = Pipe()
            process.standardOutput = pipe
            process.standardError = FileHandle.nullDevice
            do {
                try process.run()
                // Read before waiting so output cannot block on a full pipe.
                let data = pipe.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                return (process.terminationStatus, String(data: data, encoding: .utf8) ?? "")
            } catch {
                return (-1, "")
            }
        }
    }

    func connect(timeout: TimeInterval = 30) throws -> (InputStream, OutputStream) {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            guard !isCancelled else { throw CancellationError() }
            let selection = AdbDeviceList(runAdb(["devices", "-l"]).output).select()
            if case .multiple = selection { throw TransportError.multipleDevices }
            if case .single(let found) = selection, let owner = receiver(serial: found) {
                // ADB approval vouches for the tablet; this vouches for the app on the port.
                guard owner == .otter else { throw TransportError.untrustedReceiver }
                if let port = setupForward(serial: found), let streams = tryOpenSocket(port: port) {
                    lock.lock()
                    guard !cancelled else {
                        lock.unlock()
                        streams.0.close()
                        streams.1.close()
                        throw CancellationError()
                    }
                    socketPair = streams
                    lock.unlock()
                    return streams
                }
            }
            Thread.sleep(forTimeInterval: 1.0)
        }
        guard !isCancelled else { throw CancellationError() }
        throw TransportError.deviceNotFound
    }

    /// Between the listener check and the connection, Otter can close and another app can take
    /// the port, so the socket that accepted this session is checked too.
    func verifySession() throws {
        lock.lock()
        let current = serial
        lock.unlock()
        guard let current else { throw TransportError.untrustedReceiver }
        let listing = runAdb(["-s", current, "shell", Self.receiverQuery]).output
        guard Self.receiver(listing, state: Self.established) == .otter else {
            throw TransportError.untrustedReceiver
        }
    }

    func usbLinkInfo() -> USBLinkInfo? {
        lock.lock()
        let current = serial
        lock.unlock()
        return USBLinkInfo.read(serial: current)
    }

    enum Receiver: Equatable {
        case otter
        case other
    }

    static let package = "com.rokpolar.otter"
    /// One shell call: Otter's Linux uids, then every TCP socket with the uid that owns it.
    static let receiverQuery = "pm list packages -U \(package); cat /proc/net/tcp /proc/net/tcp6"

    /// Who listens on the tablet's Otter port; nil while nothing does (the app is not open).
    private func receiver(serial: String) -> Receiver? {
        Self.receiver(runAdb(["-s", serial, "shell", Self.receiverQuery]).output)
    }

    static let listen = "0A"
    static let established = "01"

    /// Who owns the Otter port's sockets in `state`, from the output of `receiverQuery`, with the
    /// same rules as sidecar_host/otter_sidecar/adb.py. With `listen`: who accepts the next
    /// connection. With `established`: who accepted the open ones. The kernel records each
    /// socket's owner, so no app can claim another app's uid.
    static func receiver(_ listing: String, state: String = listen) -> Receiver? {
        var otter = Set<String>()
        var listeners = Set<String>()
        for line in listing.split(whereSeparator: \.isNewline) {
            let fields = line.split(separator: " ").map(String.init)
            if fields.first == "package:\(package)" {
                for field in fields.dropFirst() where field.hasPrefix("uid:") {
                    otter.formUnion(field.dropFirst(4).split(separator: ",").map(String.init))
                }
            } else if fields.count > 7, fields[3] == state,
                let port = fields[1].split(separator: ":").last.flatMap({ Int($0, radix: 16) }),
                port == tabletPort
            {
                listeners.insert(fields[7])
            }
        }
        if listeners.isEmpty { return nil }
        return listeners.isSubset(of: otter) ? .otter : .other
    }

    /// Returns the Mac-side port, setting up the forward on first use.
    private func setupForward(serial found: String) -> Int? {
        lock.lock()
        defer { lock.unlock() }
        guard !cancelled else { return nil }
        if let forwardPort { return forwardPort }
        for stale in Self.staleForwards(runAdb(["-s", found, "forward", "--list"]).output, serial: found) {
            runAdb(["-s", found, "forward", "--remove", "tcp:\(stale)"])
        }
        let result = runAdb(["-s", found, "forward", "tcp:0", "tcp:\(Self.tabletPort)"])
        guard result.status == 0, let port = Self.parseForwardPort(result.output) else { return nil }
        serial = found
        forwardPort = port
        return port
    }

    /// Mac ports still forwarded to this tablet's Otter port, from `adb forward --list`. A host
    /// that was killed or crashed never removed its forward, and only one session can use the
    /// tablet, so these are left over and are removed before a new one is made.
    static func staleForwards(_ listing: String, serial: String) -> [Int] {
        listing.split(whereSeparator: \.isNewline).compactMap { line in
            let fields = line.split(separator: " ")
            guard fields.count == 3, fields[0] == serial, fields[2] == "tcp:\(tabletPort)",
                fields[1].hasPrefix("tcp:")
            else { return nil }
            return Int(fields[1].dropFirst(4))
        }
    }

    /// `adb forward tcp:0 …` prints the port it allocated.
    static func parseForwardPort(_ output: String) -> Int? {
        guard let port = Int(output.trimmingCharacters(in: .whitespacesAndNewlines)),
            (1...65535).contains(port)
        else { return nil }
        return port
    }

    private func tryOpenSocket(port: Int) -> (InputStream, OutputStream)? {
        guard !isCancelled else { return nil }
        var readStream: Unmanaged<CFReadStream>?
        var writeStream: Unmanaged<CFWriteStream>?
        CFStreamCreatePairWithSocketToHost(
            nil, "127.0.0.1" as CFString,
            UInt32(port), &readStream, &writeStream)
        guard let input = readStream?.takeRetainedValue() as InputStream?,
            let output = writeStream?.takeRetainedValue() as OutputStream?
        else { return nil }
        input.open()
        output.open()
        let deadline = Date().addingTimeInterval(2)
        while Date() < deadline && !isCancelled {
            if input.streamStatus == .open && output.streamStatus == .open {
                return (input, output)
            }
            if input.streamStatus == .error || output.streamStatus == .error { break }
            Thread.sleep(forTimeInterval: 0.05)
        }
        input.close()
        output.close()
        return nil
    }

    func close() {
        lock.lock()
        cancelled = true
        let streams = socketPair
        socketPair = nil
        let removeForward = forwardPort.flatMap { port in serial.map { ($0, port) } }
        forwardPort = nil
        lock.unlock()
        // Wake a blocking protocol read before closing its CFStream wrappers.
        if let input = streams?.0,
            let handleKey = CFStreamPropertyKey.socketNativeHandle,
            let data = input.property(
                forKey: Stream.PropertyKey(rawValue: handleKey.rawValue as String)) as? Data,
            data.count >= MemoryLayout<Int32>.size
        {
            var fd: Int32 = -1
            _ = withUnsafeMutableBytes(of: &fd) { data.copyBytes(to: $0) }
            if fd >= 0 { _ = Darwin.shutdown(fd, SHUT_RDWR) }
        }
        streams?.0.close()
        streams?.1.close()
        if let (serial, port) = removeForward {
            runAdb(["-s", serial, "forward", "--remove", "tcp:\(port)"])
        }
    }

    @discardableResult
    private func runAdb(_ args: [String]) -> (status: Int32, output: String) {
        Self.run(adbPath: adbPath, args)
    }
}

enum AdbLocator {
    static func path() -> String {
        let environment = ProcessInfo.processInfo.environment
        let configuredSDKs = ["ANDROID_HOME", "ANDROID_SDK_ROOT"].compactMap { environment[$0] }
        let sdkCandidates = configuredSDKs.map {
            URL(fileURLWithPath: $0).appendingPathComponent("platform-tools/adb").path
        }
        let home = NSHomeDirectory() + "/Library/Android/sdk/platform-tools/adb"
        let candidates =
            sdkCandidates + [
                "/opt/homebrew/bin/adb",
                "/usr/local/bin/adb",
                "/opt/homebrew/share/android-commandlinetools/platform-tools/adb",
                "/usr/local/share/android-commandlinetools/platform-tools/adb",
                home,
            ]
        return candidates.first { FileManager.default.isExecutableFile(atPath: $0) }
            ?? candidates[0]
    }
}

/// Parses `adb devices -l` with the same rules as sidecar_host/otter_sidecar/adb.py: only devices
/// in the `device` state on a USB port (`usb:` field) count. Wireless debugging (`ip:port` or an
/// mDNS `._adb-tls-connect._tcp` name), network targets and emulators are ignored.
struct AdbDeviceList {
    enum Selection: Equatable {
        case none
        case single(String)
        case multiple
    }

    let usbSerials: [String]

    init(_ output: String) {
        usbSerials = output.split(whereSeparator: \.isNewline).dropFirst().compactMap { line in
            let fields = line.split(whereSeparator: { $0 == " " || $0 == "\t" })
            guard fields.count >= 2, fields[1] == "device", !line.hasPrefix("*") else { return nil }
            let serial = String(fields[0])
            guard !serial.contains(":"), !serial.contains("._"), !serial.hasPrefix("emulator-"),
                fields.dropFirst(2).contains(where: { $0.hasPrefix("usb:") })
            else { return nil }
            return serial
        }
    }

    func select() -> Selection {
        switch usbSerials.count {
        case 0: return .none
        case 1: return .single(usbSerials[0])
        default: return .multiple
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
