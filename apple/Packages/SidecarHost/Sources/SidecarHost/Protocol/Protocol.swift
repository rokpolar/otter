import Foundation

enum PacketType: UInt8 {
    case hello = 0x01
    case config = 0x02
    case frame = 0x03
    case touch = 0x04
    case caps = 0x10
    case gesture = 0x11
}

struct HelloMessage {
    static let version: UInt16 = 1
    let width: UInt32
    let height: UInt32
    let density: UInt32
    let fps: UInt16
    let bitrateMbps: UInt16

    init?(data: Data) {
        guard data.count >= 14 else { return nil }
        let version = data.readUInt16LE(at: 0)
        guard version == Self.version else { return nil }
        width = data.readUInt32LE(at: 2)
        height = data.readUInt32LE(at: 6)
        density = data.readUInt32LE(at: 10)
        // The protocol accepts 1...8192; StreamSession fits the size to what the encoder supports.
        guard (1...8192).contains(width), (1...8192).contains(height) else { return nil }
        // fps/bitrate are optional trailing fields (older peers send 14 bytes)
        if data.count >= 18 {
            let rawFps = data.readUInt16LE(at: 14)
            let rawBitrate = data.readUInt16LE(at: 16)
            fps = (15...120).contains(rawFps) ? rawFps : 60
            bitrateMbps = (2...100).contains(rawBitrate) ? rawBitrate : 18
        } else {
            fps = 60
            bitrateMbps = 18
        }
    }
}

struct ConfigMessage {
    let sps: Data
    let pps: Data
    let width: UInt32
    let height: UInt32
    let fps: UInt16

    init(sps: Data, pps: Data, width: Int = 0, height: Int = 0, fps: Int = 0) {
        self.sps = sps
        self.pps = pps
        self.width = UInt32(width)
        self.height = UInt32(height)
        self.fps = UInt16(fps)
    }

    var serialized: Data {
        var d = Data()
        d.appendUInt16LE(UInt16(sps.count))
        d.append(sps)
        d.appendUInt16LE(UInt16(pps.count))
        d.append(pps)
        d.appendUInt32LE(width)
        d.appendUInt32LE(height)
        d.appendUInt16LE(fps)
        return d
    }
}

/// What this session supports. Sent to the tablet right before the first CONFIG (docs/PROTOCOL.md).
struct CapsMessage {
    struct Flags: OptionSet {
        let rawValue: UInt32
        static let extended = Flags(rawValue: 1 << 0)
        static let input = Flags(rawValue: 1 << 1)
        static let pressure = Flags(rawValue: 1 << 2)
        static let tilt = Flags(rawValue: 1 << 3)
        static let gestures = Flags(rawValue: 1 << 4)
        /// USB-assisted Wi-Fi pairing (docs/WIFI-PROTOCOL.md). Reserved; not advertised yet.
        static let wifiPairing = Flags(rawValue: 1 << 5)
    }

    static let macOS: UInt8 = 1
    let flags: Flags

    var serialized: Data {
        var d = Data()
        d.appendUInt16LE(1)
        d.append(Self.macOS)
        d.appendUInt32LE(flags.rawValue)
        return d
    }
}

/// A finger scroll step or a secondary click from the tablet (docs/PROTOCOL.md).
struct GestureMessage {
    enum Kind: UInt8 {
        case scroll = 0
        case secondaryClick = 1
    }

    enum Phase: UInt8 {
        case began = 0
        case changed = 1
        case ended = 2
        case momentum = 3
        case momentumEnded = 4
    }

    let kind: Kind
    let phase: Phase
    /// Normalized 0...65535 within the video frame
    let x: UInt16
    let y: UInt16
    /// Finger movement in 1/65535 of the video size, positive = right/down
    let dx: Int16
    let dy: Int16

    init?(data: Data) {
        guard data.count >= 10,
            let kind = Kind(rawValue: data[0]),
            let phase = Phase(rawValue: data[1])
        else { return nil }
        self.kind = kind
        self.phase = phase
        x = data.readUInt16LE(at: 2)
        y = data.readUInt16LE(at: 4)
        dx = Int16(bitPattern: data.readUInt16LE(at: 6))
        dy = Int16(bitPattern: data.readUInt16LE(at: 8))
    }
}

struct TouchMessage {
    enum Action: UInt8 {
        case down = 0
        case move = 1
        case up = 2
        case hover = 3
    }

    enum Tool: UInt8 {
        case finger = 0
        case stylus = 1
        case eraser = 2
    }

    let action: Action
    let tool: Tool
    /// Normalized 0...65535 within the video frame
    let x: UInt16
    let y: UInt16
    /// Normalized 0...65535
    let pressure: UInt16
    /// Pen tilt, -1...1 (0 when the peer doesn't send tilt)
    let tiltX: Double
    let tiltY: Double

    init?(data: Data) {
        guard data.count >= 8,
            let action = Action(rawValue: data[0]),
            let tool = Tool(rawValue: data[1])
        else { return nil }
        self.action = action
        self.tool = tool
        x = data.readUInt16LE(at: 2)
        y = data.readUInt16LE(at: 4)
        pressure = data.readUInt16LE(at: 6)
        // Optional trailing tilt bytes (i8, -127...127)
        if data.count >= 10 {
            tiltX = Double(Int8(bitPattern: data[8])) / 127.0
            tiltY = Double(Int8(bitPattern: data[9])) / 127.0
        } else {
            tiltX = 0
            tiltY = 0
        }
    }
}

enum ProtocolError: Error, LocalizedError {
    case invalidPacket
    case payloadTooLarge
    case unsupportedHello
    case helloTimedOut

    var errorDescription: String? {
        switch self {
        case .invalidPacket: return L("Lost the connection to the tablet. Reconnecting.")
        case .payloadTooLarge: return L("Received invalid data from the tablet. Reconnecting.")
        case .helloTimedOut: return L("The tablet didn't send its connection settings. Reconnecting.")
        case .unsupportedHello:
            return L("This tablet app's protocol version isn't supported. Update Otter on the tablet and the computer.")
        }
    }
}

/// Returns the next known packet. Packets with an unknown type byte are skipped, matching the
/// Android and Python peers, so a newer peer can add optional packet types without ending
/// the session (see docs/PROTOCOL.md).
func readPacket(from stream: InputStream, isCancelled: (() -> Bool)? = nil) throws -> (
    PacketType, Data
) {
    while true {
        let lengthData = try stream.readExact(count: 4, isCancelled: isCancelled)
        let length = Int(lengthData.readUInt32LE(at: 0))
        guard length > 0, length <= 4 * 1024 * 1024 else {
            throw ProtocolError.payloadTooLarge
        }
        let payload = try stream.readExact(count: length, isCancelled: isCancelled)
        guard let type = PacketType(rawValue: payload[0]) else { continue }
        return (type, payload.subdata(in: 1..<payload.count))
    }
}

/// How long the host waits for the tablet's HELLO, in two parts: for the first byte, while the
/// tablet may still be starting the app, then for the rest of the packet once it has begun. A
/// HELLO is a few bytes, so a peer that stops partway through is stuck and is dropped quickly.
struct HelloTimeout: Equatable {
    var firstByte: TimeInterval
    var rest: TimeInterval
}

/// Reads the tablet's first packet, which must be HELLO. A tablet that keeps the connection open
/// but never answers, or stalls mid-packet, ends the attempt with `ProtocolError.helloTimedOut` so
/// the session can reconnect. A stream that reports its end or an error ends it at once.
func readHello(
    from stream: InputStream, timeout: HelloTimeout, isStopped: @escaping () -> Bool
) throws -> HelloMessage {
    let firstByteDeadline = ProcessInfo.processInfo.systemUptime + timeout.firstByte
    while !stream.hasBytesAvailable {
        if isStopped() { throw CancellationError() }
        switch stream.streamStatus {
        case .closed, .atEnd, .error:
            throw stream.streamError ?? ProtocolError.invalidPacket
        default: break
        }
        if ProcessInfo.processInfo.systemUptime >= firstByteDeadline {
            throw ProtocolError.helloTimedOut
        }
        Thread.sleep(forTimeInterval: 0.001)
    }

    let deadline = ProcessInfo.processInfo.systemUptime + timeout.rest
    let packet: (type: PacketType, body: Data)
    do {
        packet = try readPacket(
            from: stream, isCancelled: { isStopped() || ProcessInfo.processInfo.systemUptime >= deadline })
    } catch is CancellationError where !isStopped() {
        throw ProtocolError.helloTimedOut
    }
    guard packet.type == .hello, let hello = HelloMessage(data: packet.body) else {
        throw ProtocolError.unsupportedHello
    }
    return hello
}

func writePacket(type: PacketType, body: Data, to stream: OutputStream) throws {
    var payload = Data([type.rawValue])
    payload.append(body)
    try writePacket(payload: payload, to: stream)
}

func writePacket(payload: Data, to stream: OutputStream) throws {
    var length = UInt32(payload.count).littleEndian
    let lengthData = Data(bytes: &length, count: 4)
    try stream.writeExact(lengthData)
    try stream.writeExact(payload)
}

extension Data {
    func readUInt16LE(at offset: Int) -> UInt16 {
        UInt16(self[offset]) | (UInt16(self[offset + 1]) << 8)
    }

    func readUInt32LE(at offset: Int) -> UInt32 {
        UInt32(self[offset])
            | (UInt32(self[offset + 1]) << 8)
            | (UInt32(self[offset + 2]) << 16)
            | (UInt32(self[offset + 3]) << 24)
    }

    mutating func appendUInt16LE(_ value: UInt16) {
        var v = value.littleEndian
        append(Data(bytes: &v, count: 2))
    }

    mutating func appendUInt32LE(_ value: UInt32) {
        var v = value.littleEndian
        append(Data(bytes: &v, count: 4))
    }

    mutating func appendUInt64LE(_ value: UInt64) {
        var v = value.littleEndian
        append(Data(bytes: &v, count: 8))
    }
}

extension InputStream {
    func readExact(count: Int, isCancelled: (() -> Bool)? = nil) throws -> Data {
        var buffer = Data()
        buffer.reserveCapacity(count)
        var remaining = count
        var chunk = [UInt8](repeating: 0, count: min(65536, count))
        while remaining > 0 {
            if let isCancelled {
                if isCancelled() { throw CancellationError() }
                switch streamStatus {
                case .closed, .atEnd, .error:
                    throw streamError ?? ProtocolError.invalidPacket
                default: break
                }
                // CFReadStreamRead can remain blocked after another thread closes it.
                // Check cancellation between partial header/body reads as well.
                if !hasBytesAvailable {
                    Thread.sleep(forTimeInterval: 0.001)
                    continue
                }
            }
            let toRead = min(chunk.count, remaining)
            let read = self.read(&chunk, maxLength: toRead)
            if read < 0 {
                throw streamError ?? ProtocolError.invalidPacket
            }
            if read == 0 {
                throw ProtocolError.invalidPacket
            }
            buffer.append(contentsOf: chunk.prefix(read))
            remaining -= read
        }
        return buffer
    }
}

extension OutputStream {
    func writeExact(_ data: Data) throws {
        try data.withUnsafeBytes { raw in
            guard let base = raw.baseAddress?.assumingMemoryBound(to: UInt8.self) else { return }
            var offset = 0
            while offset < data.count {
                let written = write(base.advanced(by: offset), maxLength: data.count - offset)
                if written <= 0 {
                    throw streamError ?? ProtocolError.invalidPacket
                }
                offset += written
            }
        }
    }
}
