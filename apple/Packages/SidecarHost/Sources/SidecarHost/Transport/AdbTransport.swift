import Darwin
import Foundation

protocol StreamTransport: AnyObject {
    func connect(timeout: TimeInterval) throws -> (InputStream, OutputStream)
    func close()
    func usbLinkInfo() -> USBLinkInfo?
}

final class AdbTransport: StreamTransport {
    static let port: Int = 27183
    private let adbPath: String
    private let lock = NSLock()
    private var socketPair: (InputStream, OutputStream)?
    private var forwardActive = false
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

    static func listDevices(adbPath: String) -> String? {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: adbPath)
        process.arguments = ["devices"]
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
            // Read before waiting so a large listing cannot block on a full pipe.
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            process.waitUntilExit()
            return String(data: data, encoding: .utf8)
        } catch {
            return nil
        }
    }

    func connect(timeout: TimeInterval = 30) throws -> (InputStream, OutputStream) {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            guard !isCancelled else { throw CancellationError() }
            let selection = AdbDeviceList(Self.listDevices(adbPath: adbPath) ?? "").select()
            if case .multiple = selection { throw TransportError.multipleDevices }
            if case .single(let found) = selection {
                setupForward(serial: found)
                if let streams = tryOpenSocket() {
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

    func usbLinkInfo() -> USBLinkInfo? {
        lock.lock()
        let current = serial
        lock.unlock()
        return USBLinkInfo.read(serial: current)
    }

    private func setupForward(serial found: String) {
        lock.lock()
        defer { lock.unlock() }
        guard !cancelled, !forwardActive else { return }
        if runAdb(["-s", found, "forward", "tcp:\(Self.port)", "tcp:\(Self.port)"]) == 0 {
            serial = found
            forwardActive = true
        }
    }

    private func tryOpenSocket() -> (InputStream, OutputStream)? {
        guard !isCancelled else { return nil }
        var readStream: Unmanaged<CFReadStream>?
        var writeStream: Unmanaged<CFWriteStream>?
        CFStreamCreatePairWithSocketToHost(
            nil, "127.0.0.1" as CFString,
            UInt32(Self.port), &readStream, &writeStream)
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
        let removeForward = forwardActive ? serial : nil
        forwardActive = false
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
        if let removeForward {
            _ = runAdb(["-s", removeForward, "forward", "--remove", "tcp:\(Self.port)"])
        }
    }

    @discardableResult
    private func runAdb(_ args: [String]) -> Int32 {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: adbPath)
        process.arguments = args
        process.standardOutput = Pipe()
        process.standardError = Pipe()
        do {
            try process.run()
            process.waitUntilExit()
            return process.terminationStatus
        } catch {
            return -1
        }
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

/// Parses `adb devices` with the same rules as sidecar_host/otter_sidecar/adb.py: only USB
/// devices in the `device` state count; emulators and network targets (`host:port`) are ignored.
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
            guard !serial.contains(":"), !serial.hasPrefix("emulator-") else { return nil }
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
    case multipleDevices
    case notConnected
    case aoaFailed(String)

    var errorDescription: String? {
        switch self {
        case .deviceNotFound: return "Android 태블릿을 찾지 못했어요. USB 디버깅을 허용했는지 확인하세요."
        case .multipleDevices:
            return "Android 기기가 여러 대 연결됐어요. 사용할 태블릿 한 대만 USB로 연결하세요."
        case .notConnected: return "Transport not connected"
        case .aoaFailed(let msg): return "AOA failed: \(msg)"
        }
    }
}
