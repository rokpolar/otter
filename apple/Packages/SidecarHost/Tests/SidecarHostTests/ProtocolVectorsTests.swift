import CoreMedia
import Foundation
import XCTest

@testable import SidecarHost

/// Shared protocol v1 vectors (protocol/vectors/v1.json), also run by Android and Python.
final class ProtocolVectorsTests: XCTestCase {
    private static let vectors: [String: Any] = {
        let url = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .appendingPathComponent("../../../../../protocol/vectors/v1.json")
        let data = try! Data(contentsOf: url.standardizedFileURL)
        return try! JSONSerialization.jsonObject(with: data) as! [String: Any]
    }()

    private func cases(_ kind: String) -> [[String: Any]] {
        Self.vectors[kind] as! [[String: Any]]
    }

    private func hex(_ value: Any?) -> Data {
        let text = value as! String
        return Data(stride(from: 0, to: text.count, by: 2).map { offset in
            let start = text.index(text.startIndex, offsetBy: offset)
            return UInt8(text[start..<text.index(start, offsetBy: 2)], radix: 16)!
        })
    }

    func testReaderFramesKnownPacketsAndSkipsUnknownTypes() {
        for test in cases("packets") {
            let name = test["name"] as! String
            var wire = hex(test["stream"])
            wire.append(Data(count: test["padZeros"] as? Int ?? 0))
            let stream = InputStream(data: wire)
            stream.open()
            defer { stream.close() }
            let known = (test["expect"] as! [[String: Int]]).filter {
                PacketType(rawValue: UInt8($0["type"]!)) != nil
            }
            for want in known {
                guard let (type, body) = try? readPacket(from: stream) else {
                    return XCTFail("\(name): missing packet")
                }
                XCTAssertEqual(Int(type.rawValue), want["type"], name)
                XCTAssertEqual(body.count, want["bodyLength"], name)
            }
            XCTAssertThrowsError(try readPacket(from: stream), name) { error in
                let expected: ProtocolError =
                    test["end"] as! String == "reject" ? .payloadTooLarge : .invalidPacket
                XCTAssertEqual(error as? ProtocolError, expected, name)
            }
        }
    }

    /// This host never offers a camera or a microphone, but a tablet that sends one anyway must not
    /// end the session.
    func testCameraAndMicPacketsAreSkipped() throws {
        var wire = Data()
        let kinds = [
            (0x20, "cameraStart"), (0x21, "cameraFrame"), (0x22, "cameraStop"),
            (0x24, "micStart"), (0x25, "micData"), (0x26, "micStop"),
        ]
        for (kind, name) in kinds {
            XCTAssertFalse(cases(name).isEmpty, name)
            for test in cases(name) {
                let body = hex(test["body"])
                wire.appendUInt32LE(UInt32(body.count + 1))
                wire.append(UInt8(kind))
                wire.append(body)
            }
        }
        wire.append(contentsOf: [2, 0, 0, 0, PacketType.touch.rawValue, 9])
        let stream = InputStream(data: wire)
        stream.open()
        defer { stream.close() }
        let (type, body) = try readPacket(from: stream)
        XCTAssertEqual(type, .touch)
        XCTAssertEqual(body, Data([9]))
    }

    func testHello() {
        for test in cases("hello") {
            let name = test["name"] as! String
            let hello = HelloMessage(data: hex(test["body"]))
            guard let want = test["expect"] as? [String: Int] else {
                XCTAssertNil(hello, name)
                continue
            }
            guard let hello else { return XCTFail("\(name): rejected") }
            XCTAssertEqual(Int(hello.width), want["width"], name)
            XCTAssertEqual(Int(hello.height), want["height"], name)
            XCTAssertEqual(Int(hello.density), want["density"], name)
            XCTAssertEqual(Int(hello.fps), want["fps"], name)
            XCTAssertEqual(Int(hello.bitrateMbps), want["bitrate"], name)
        }
    }

    func testTouch() {
        for test in cases("touch") {
            let name = test["name"] as! String
            let touch = TouchMessage(data: hex(test["body"]))
            guard let want = test["expect"] as? [String: Int] else {
                XCTAssertNil(touch, name)
                continue
            }
            guard let touch else { return XCTFail("\(name): rejected") }
            XCTAssertEqual(Int(touch.action.rawValue), want["action"], name)
            XCTAssertEqual(Int(touch.tool.rawValue), want["tool"], name)
            XCTAssertEqual(Int(touch.x), want["x"], name)
            XCTAssertEqual(Int(touch.y), want["y"], name)
            XCTAssertEqual(Int(touch.pressure), want["pressure"], name)
            XCTAssertEqual(Int((touch.tiltX * 127).rounded()), want["tiltX"], name)
            XCTAssertEqual(Int((touch.tiltY * 127).rounded()), want["tiltY"], name)
        }
    }

    func testGesture() {
        for test in cases("gesture") {
            let name = test["name"] as! String
            let gesture = GestureMessage(data: hex(test["body"]))
            guard let want = test["expect"] as? [String: Int] else {
                XCTAssertNil(gesture, name)
                continue
            }
            guard let gesture else { return XCTFail("\(name): rejected") }
            XCTAssertEqual(Int(gesture.kind.rawValue), want["kind"], name)
            XCTAssertEqual(Int(gesture.phase.rawValue), want["phase"], name)
            XCTAssertEqual(Int(gesture.x), want["x"], name)
            XCTAssertEqual(Int(gesture.y), want["y"], name)
            XCTAssertEqual(Int(gesture.dx), want["dx"], name)
            XCTAssertEqual(Int(gesture.dy), want["dy"], name)
        }
    }

    func testHostSerializesCanonicalCaps() {
        let bits: [(String, CapsMessage.Flags)] = [
            ("extended", .extended), ("input", .input), ("pressure", .pressure), ("tilt", .tilt),
            ("gestures", .gestures), ("wifiPairing", .wifiPairing),
            ("camera", .camera), ("mic", .mic),
        ]
        let cases = cases("caps").filter {
            $0["canonical"] as? Bool == true && ($0["expect"] as! [String: Any])["os"] as! Int == 1
        }
        XCTAssertFalse(cases.isEmpty)
        for test in cases {
            let want = test["expect"] as! [String: Any]
            let flags = bits.reduce(into: CapsMessage.Flags()) { result, bit in
                if want[bit.0] as! Bool { result.insert(bit.1) }
            }
            XCTAssertEqual(CapsMessage(flags: flags).serialized, hex(test["body"]), test["name"] as! String)
        }
    }

    func testHostSerializesCanonicalConfigAndFrame() {
        for test in cases("config") where test["canonical"] as? Bool == true {
            let want = test["expect"] as! [String: Any]
            let config = ConfigMessage(
                sps: hex(want["sps"]), pps: hex(want["pps"]),
                width: want["width"] as! Int, height: want["height"] as! Int, fps: want["fps"] as! Int)
            XCTAssertEqual(config.serialized, hex(test["body"]), test["name"] as! String)
        }
        for test in cases("frame") where test["canonical"] as? Bool == true {
            let want = test["expect"] as! [String: Any]
            // The encoder hands over AVCC: each NAL prefixed by a 4-byte big-endian length.
            var avcc = Data()
            for nal in (want["nals"] as! [String]).map(hex) {
                avcc.append(contentsOf: withUnsafeBytes(of: UInt32(nal.count).bigEndian, Array.init))
                avcc.append(nal)
            }
            let pts = CMTime(value: CMTimeValue(want["pts"] as! Int), timescale: 1_000_000)
            let payload = avcc.withUnsafeMutableBytes { raw in
                H264Encoder.buildFramePayload(
                    avcc: raw.baseAddress!.assumingMemoryBound(to: Int8.self), length: raw.count,
                    pts: pts, isKeyframe: want["keyframe"] as! Bool)
            }
            XCTAssertEqual(payload, Data([PacketType.frame.rawValue]) + hex(test["body"]),
                           test["name"] as! String)
        }
    }
}
