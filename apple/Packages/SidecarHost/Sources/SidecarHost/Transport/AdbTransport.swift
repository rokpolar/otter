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

    static func deviceConnected(adbPath: String = AdbLocator.path()) -> Bool {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: adbPath)
        process.arguments = ["devices"]
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = Pipe()
        do {
            try process.run()
            process.waitUntilExit()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            let text = String(data: data, encoding: .utf8) ?? ""
            return text.contains("\tdevice")
        } catch {
            return false
        }
    }

    func connect(timeout: TimeInterval = 30) throws -> (InputStream, OutputStream) {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            guard !isCancelled else { throw CancellationError() }
            if Self.deviceConnected(adbPath: adbPath) {
                setupForward()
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
        let process = Process()
        process.executableURL = URL(fileURLWithPath: adbPath)
        process.arguments = ["get-serialno"]
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            process.waitUntilExit()
            guard process.terminationStatus == 0 else { return nil }
            let serial = String(data: data, encoding: .utf8)?
                .trimmingCharacters(in: .whitespacesAndNewlines)
            return USBLinkInfo.read(serial: serial)
        } catch {
            return nil
        }
    }

    private func setupForward() {
        lock.lock()
        defer { lock.unlock() }
        guard !cancelled, !forwardActive else { return }
        if runAdb(["forward", "tcp:\(Self.port)", "tcp:\(Self.port)"]) == 0 {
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
        let removeForward = forwardActive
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
        if removeForward {
            _ = runAdb(["forward", "--remove", "tcp:\(Self.port)"])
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

enum TransportError: Error, LocalizedError {
    case deviceNotFound
    case notConnected
    case aoaFailed(String)

    var errorDescription: String? {
        switch self {
        case .deviceNotFound: return "No Android device found (enable USB debugging)"
        case .notConnected: return "Transport not connected"
        case .aoaFailed(let msg): return "AOA failed: \(msg)"
        }
    }
}
