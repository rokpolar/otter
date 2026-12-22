import Darwin
import Foundation

/// Why a byte-stream call ended without data. Cancellation through `isCancelled` throws
/// `CancellationError` instead, so a caller can tell its own stop from a stuck peer.
enum ByteStreamError: Error, Equatable {
    /// The deadline passed before any byte could be read or written. Nothing was consumed.
    case timedOut
    /// `close()` was called on this stream, from this thread or another one.
    case closed
}

/// The receiving half of a connection. Deadlines are `ProcessInfo.systemUptime` values.
protocol ByteReader: AnyObject {
    /// Waits for data and returns between 1 and `maxLength` bytes, or empty `Data` once the peer
    /// has finished sending. Throws `CancellationError` when `isCancelled` returns true and
    /// `ByteStreamError.timedOut` when `deadline` passes, in both cases without consuming
    /// anything, so a later read still gets every byte. `close()` from another thread ends a
    /// blocked read promptly with `ByteStreamError.closed`. `isCancelled` is polled while the read
    /// waits, every 10 ms at first and at least every `IdleWait.longest` on a quiet connection.
    func read(maxLength: Int, deadline: TimeInterval?, isCancelled: () -> Bool) throws -> Data
}

/// The sending half of a connection.
protocol ByteWriter: AnyObject {
    /// Hands the stream a prefix of `data` and returns its length, which is at least 1 for
    /// non-empty data and may be less than `data.count`. Waits while the stream cannot take more;
    /// the deadline bounds that wait, so it is a deadline on write progress. Errors as for `read`.
    func write(_ data: Data, deadline: TimeInterval?, isCancelled: () -> Bool) throws -> Int
}

/// One connection to the tablet, whatever carries it: ADB loopback, the AOA accessory or Wi-Fi.
protocol ByteStream: ByteReader, ByteWriter {
    /// True once the stream was closed, failed or reached its end.
    var isFinished: Bool { get }
    /// Closes both directions and wakes every blocked read or write. Safe to call more than once
    /// and from any thread.
    func close()
}

extension ByteReader {
    /// Reads exactly `count` bytes. A stream that ends first throws `ProtocolError.invalidPacket`.
    func readExact(
        count: Int, deadline: TimeInterval? = nil, isCancelled: () -> Bool = { false }
    ) throws -> Data {
        var buffer = Data()
        buffer.reserveCapacity(count)
        while buffer.count < count {
            let chunk = try read(
                maxLength: min(65536, count - buffer.count), deadline: deadline, isCancelled: isCancelled)
            if chunk.isEmpty { throw ProtocolError.invalidPacket }
            buffer.append(chunk)
        }
        return buffer
    }
}

extension ByteWriter {
    /// Writes all of `data`. `progressTimeout` bounds each wait for the stream to take more bytes,
    /// not the whole write, so a slow but moving link is not cut off while a stuck one is.
    func writeAll(
        _ data: Data, progressTimeout: TimeInterval? = nil, isCancelled: () -> Bool = { false }
    ) throws {
        var offset = data.startIndex
        while offset < data.endIndex {
            let deadline = progressTimeout.map { ProcessInfo.processInfo.systemUptime + $0 }
            let written = try write(
                data[offset...], deadline: deadline, isCancelled: isCancelled)
            guard written > 0 else { throw ProtocolError.invalidPacket }
            offset += written
        }
    }
}

/// How long one wait for data may last before the stop conditions are checked again. A tablet that
/// nobody touches is silent for minutes, so waits grow while nothing happens. Data and `close()`
/// end a wait at once; only a cancellation without a close can take `longest`.
struct IdleWait {
    static let longest: TimeInterval = 0.25
    private var step: TimeInterval = 0.01

    mutating func next(until deadline: TimeInterval?, now: TimeInterval) -> TimeInterval {
        defer { step = min(step * 2, Self.longest) }
        return min(step, deadline.map { max(0, $0 - now) } ?? step)
    }
}

/// An input stream whose data arrives on a descriptor that `poll` can wait for.
protocol DescriptorInput: InputStream {
    var descriptor: Int32 { get }
}

/// Polls until `ready` or a stop condition; shared by the adapters that cannot block on a wakeup.
/// `descriptor` gives a readable descriptor to sleep on, or nil to look every millisecond.
private func pollUntil(
    deadline: TimeInterval?, isCancelled: () -> Bool, isClosed: () -> Bool,
    descriptor: () -> Int32? = { nil }, ready: () throws -> Bool
) throws {
    var idle = IdleWait()
    var wasReadable = false
    while true {
        if isClosed() { throw ByteStreamError.closed }
        if isCancelled() { throw CancellationError() }
        if try ready() { return }
        let now = ProcessInfo.processInfo.systemUptime
        if let deadline, now >= deadline { throw ByteStreamError.timedOut }
        if let descriptor = descriptor() {
            var request = pollfd(fd: descriptor, events: Int16(POLLIN), revents: 0)
            let milliseconds = max(1, Int32(idle.next(until: deadline, now: now) * 1000))
            let isReadable = poll(&request, 1, milliseconds) != 0
            defer { wasReadable = isReadable }
            // Readable twice, yet the stream has nothing to give: don't spin on it.
            if !isReadable || !wasReadable { continue }
        }
        Thread.sleep(forTimeInterval: 0.001)
    }
}

/// Adapts a Foundation stream pair: CFStream sockets (ADB loopback) and the AOA file descriptor.
///
/// Reads poll `hasBytesAvailable` before reading, so a read never enters a blocking call
/// without data: CFReadStreamRead can stay blocked after another thread closes the stream.
/// A write with no deadline blocks in the stream as USB writes always have, and `close()`
/// shuts the socket down to wake it; with a deadline it waits for `hasSpaceAvailable` first.
final class FoundationByteStream: ByteStream {
    let input: InputStream?
    let output: OutputStream?
    private let lock = NSLock()
    private var closed = false

    init(input: InputStream?, output: OutputStream? = nil) {
        self.input = input
        self.output = output
    }

    private var isClosed: Bool {
        lock.lock()
        defer { lock.unlock() }
        return closed
    }

    /// The descriptor behind `input`; nil for a stream without one.
    private var inputDescriptor: Int32? {
        if let input = input as? DescriptorInput { return input.descriptor }
        guard let input, let key = CFStreamPropertyKey.socketNativeHandle,
            let data = input.property(forKey: Stream.PropertyKey(rawValue: key.rawValue as String)) as? Data,
            data.count >= MemoryLayout<Int32>.size
        else { return nil }
        var descriptor: Int32 = -1
        _ = withUnsafeMutableBytes(of: &descriptor) { data.copyBytes(to: $0) }
        return descriptor >= 0 ? descriptor : nil
    }

    var isFinished: Bool {
        if isClosed { return true }
        guard let input else { return output.map { $0.streamStatus == .error } ?? true }
        switch input.streamStatus {
        case .atEnd, .closed, .error: return true
        default: return false
        }
    }

    func read(maxLength: Int, deadline: TimeInterval?, isCancelled: () -> Bool) throws -> Data {
        precondition(maxLength > 0)
        guard let input else { throw ByteStreamError.closed }
        var atEnd = false
        try pollUntil(
            deadline: deadline, isCancelled: isCancelled, isClosed: { isClosed }, descriptor: { inputDescriptor }
        ) {
            if input.hasBytesAvailable { return true }
            switch input.streamStatus {
            case .atEnd:
                atEnd = true
                return true
            case .closed: throw ByteStreamError.closed
            case .error: throw input.streamError ?? ProtocolError.invalidPacket
            default: return false
            }
        }
        if atEnd { return Data() }
        var chunk = [UInt8](repeating: 0, count: min(maxLength, 65536))
        let count = input.read(&chunk, maxLength: chunk.count)
        if count < 0 {
            throw isClosed ? ByteStreamError.closed : (input.streamError ?? ProtocolError.invalidPacket)
        }
        return Data(chunk.prefix(count))
    }

    func write(_ data: Data, deadline: TimeInterval?, isCancelled: () -> Bool) throws -> Int {
        guard !data.isEmpty else { return 0 }
        guard let output else { throw ByteStreamError.closed }
        if deadline == nil {
            if isClosed { throw ByteStreamError.closed }
            if isCancelled() { throw CancellationError() }
        } else {
            try pollUntil(deadline: deadline, isCancelled: isCancelled, isClosed: { isClosed }) {
                if output.hasSpaceAvailable { return true }
                switch output.streamStatus {
                case .atEnd, .closed, .error: throw output.streamError ?? ByteStreamError.closed
                default: return false
                }
            }
        }
        let written = data.withUnsafeBytes { raw -> Int in
            guard let base = raw.baseAddress?.assumingMemoryBound(to: UInt8.self) else { return 0 }
            return output.write(base, maxLength: raw.count)
        }
        if written <= 0 {
            throw isClosed ? ByteStreamError.closed : (output.streamError ?? ProtocolError.invalidPacket)
        }
        return written
    }

    func close() {
        lock.lock()
        let wasClosed = closed
        closed = true
        lock.unlock()
        guard !wasClosed else { return }
        // Wake a write blocked in the socket before closing its CFStream wrappers.
        if !(input is DescriptorInput), let inputDescriptor { _ = Darwin.shutdown(inputDescriptor, SHUT_RDWR) }
        input?.close()
        output?.close()
    }
}
