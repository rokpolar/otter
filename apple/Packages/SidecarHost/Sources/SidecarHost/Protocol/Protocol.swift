import Foundation

enum PacketType: UInt8 {
    case hello = 0x01
    case config = 0x02
    case frame = 0x03
    case touch = 0x04
}

struct HelloMessage {
    static let version: UInt16 = 1
    let width: UInt32
    let height: UInt32
    let density: UInt32
    let fps: UInt16
    let bitrateMbps: UInt16

    init(width: UInt32, height: UInt32, density: UInt32, fps: UInt16 = 60, bitrateMbps: UInt16 = 18)
    {
        self.width = width
        self.height = height
        self.density = density
        self.fps = fps
        self.bitrateMbps = bitrateMbps
    }

    init?(data: Data) {
        guard data.count >= 14 else { return nil }
        let version = data.readUInt16LE(at: 0)
        guard version == Self.version else { return nil }
        width = data.readUInt32LE(at: 2)
        height = data.readUInt32LE(at: 6)
        density = data.readUInt32LE(at: 10)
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

    var serialized: Data {
        var d = Data()
        d.appendUInt16LE(Self.version)
        d.appendUInt32LE(width)
        d.appendUInt32LE(height)
        d.appendUInt32LE(density)
        d.appendUInt16LE(fps)
        d.appendUInt16LE(bitrateMbps)
        return d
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

    init?(data: Data) {
        var offset = 0
        guard let spsLen = data.readUInt16LEOptional(at: offset) else { return nil }
        offset += 2
        guard offset + Int(spsLen) <= data.count else { return nil }
        sps = data.subdata(in: offset..<offset + Int(spsLen))
        offset += Int(spsLen)
        guard let ppsLen = data.readUInt16LEOptional(at: offset) else { return nil }
        offset += 2
        guard offset + Int(ppsLen) <= data.count else { return nil }
        pps = data.subdata(in: offset..<offset + Int(ppsLen))
        offset += Int(ppsLen)
        if offset + 10 <= data.count {
            width = data.readUInt32LE(at: offset)
            height = data.readUInt32LE(at: offset + 4)
            fps = data.readUInt16LE(at: offset + 8)
        } else {
            width = 0
            height = 0
            fps = 0
        }
    }
}

struct FrameMessage {
    let ptsMicros: UInt64
    let isKeyframe: Bool
    let nals: [Data]

    init(ptsMicros: UInt64, isKeyframe: Bool, nals: [Data]) {
        self.ptsMicros = ptsMicros
        self.isKeyframe = isKeyframe
        self.nals = nals
    }

    var serialized: Data {
        var d = Data()
        d.appendUInt64LE(ptsMicros)
        d.append(isKeyframe ? UInt8(1) : UInt8(0))
        d.appendUInt16LE(UInt16(nals.count))
        for nal in nals {
            d.appendUInt32LE(UInt32(nal.count))
            d.append(nal)
        }
        return d
    }

    init?(data: Data) {
        guard data.count >= 11 else { return nil }
        ptsMicros = data.readUInt64LE(at: 0)
        isKeyframe = data[8] != 0
        let nalCount = Int(data.readUInt16LE(at: 9))
        var offset = 11
        var parsed: [Data] = []
        for _ in 0..<nalCount {
            guard offset + 4 <= data.count else { return nil }
            let nalLen = Int(data.readUInt32LE(at: offset))
            offset += 4
            guard offset + nalLen <= data.count else { return nil }
            parsed.append(data.subdata(in: offset..<offset + nalLen))
            offset += nalLen
        }
        nals = parsed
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

enum ProtocolError: Error {
    case invalidPacket
    case payloadTooLarge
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

    func readUInt16LEOptional(at offset: Int) -> UInt16? {
        guard offset + 2 <= count else { return nil }
        return readUInt16LE(at: offset)
    }

    func readUInt32LE(at offset: Int) -> UInt32 {
        UInt32(self[offset])
            | (UInt32(self[offset + 1]) << 8)
            | (UInt32(self[offset + 2]) << 16)
            | (UInt32(self[offset + 3]) << 24)
    }

    func readUInt64LE(at offset: Int) -> UInt64 {
        var value: UInt64 = 0
        for i in 0..<8 {
            value |= UInt64(self[offset + i]) << (UInt8(i) * 8)
        }
        return value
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
