import Foundation
import XCTest

@testable import SidecarHost

/// Shared Wi-Fi contract vectors (protocol/vectors/wifi_v1.json), also run by Android and Python.
final class WifiVectorsTests: XCTestCase {
    private typealias W = WifiContract

    private static let vectors: [String: Any] = {
        let url = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .appendingPathComponent("../../../../../protocol/vectors/wifi_v1.json")
        let data = try! Data(contentsOf: url.standardizedFileURL)
        return try! JSONSerialization.jsonObject(with: data) as! [String: Any]
    }()

    private func cases(_ kind: String) -> [[String: Any]] {
        Self.vectors[kind] as! [[String: Any]]
    }

    private func hex(_ value: Any?) -> Data {
        let text = value as! String
        var data = Data(capacity: text.utf8.count / 2)
        var index = text.startIndex
        while index < text.endIndex {
            let next = text.index(index, offsetBy: 2)
            data.append(UInt8(text[index..<next], radix: 16)!)
            index = next
        }
        return data
    }

    private func b64(_ value: Any?) -> Data { try! W.decodeBase64url(value as! String) }

    /// Mirrors a JSONSerialization object into the contract's value type.
    private func object(_ dictionary: [String: Any]) -> W.Object {
        dictionary.mapValues { value -> W.JSON in
            if let number = value as? NSNumber, CFGetTypeID(number) == CFBooleanGetTypeID() {
                return .bool(number.boolValue)
            }
            if let number = value as? NSNumber { return .integer(number.uint64Value) }
            if let items = value as? [String] { return .strings(items) }
            return .string(value as! String)
        }
    }

    func testConstants() {
        let k = Self.vectors["constants"] as! [String: Any]
        XCTAssertEqual(Data((k["prefaceMagic"] as! String).utf8), W.prefaceMagic)
        XCTAssertEqual(k["networkVersion"] as? Int, Int(W.networkVersion))
        XCTAssertEqual(k["features"] as? [String: Int],
                       ["heartbeat": Int(W.featureHeartbeat), "recvReport": Int(W.featureRecvReport)])
        XCTAssertEqual(k["maxAuthMessage"] as? Int, W.maxAuthMessage)
        XCTAssertEqual(hex(k["proofDomain"]), W.proofDomain)
        XCTAssertEqual(k["invitationPrefix"] as? String, W.invitationPrefix)
        XCTAssertEqual(k["maxInvitationJson"] as? Int, W.maxInvitationJSON)
        XCTAssertEqual(k["expirySkewSeconds"] as? Int, Int(W.expirySkewSeconds))
        XCTAssertEqual(k["preferredTcpPort"] as? Int, Int(W.preferredTCPPort))
        XCTAssertEqual(k["discoveryGroup"] as? String, W.discoveryGroup)
        XCTAssertEqual(k["discoveryPort"] as? Int, Int(W.discoveryPort))
        XCTAssertEqual(Data((k["discoveryMagic"] as! String).utf8), W.discoveryMagic)
        XCTAssertEqual(k["maxDiscoveryDatagram"] as? Int, W.maxDiscoveryDatagram)
        XCTAssertEqual(Set(k["errorCodes"] as! [String]), W.errorCodes)
        let types = k["controlTypes"] as! [String: Int]
        XCTAssertEqual(types["ping"], Int(W.ControlType.ping.rawValue))
        XCTAssertEqual(types["pong"], Int(W.ControlType.pong.rawValue))
        XCTAssertEqual(types["recvReport"], Int(W.ControlType.recvReport.rawValue))
        XCTAssertEqual(types["wifiOffer"], Int(W.ControlType.wifiOffer.rawValue))
        XCTAssertEqual(types["wifiProvision"], Int(W.ControlType.wifiProvision.rawValue))
        XCTAssertEqual(types["wifiProvisionResult"], Int(W.ControlType.wifiProvisionResult.rawValue))
        XCTAssertEqual(k["capsWifiPairing"] as? Int, Int(CapsMessage.Flags.wifiPairing.rawValue))
        let wired: [W.ControlType: PacketType] = [
            .ping: .ping, .pong: .pong, .recvReport: .recvReport,
            .wifiOffer: .wifiOffer, .wifiProvision: .wifiProvision, .wifiProvisionResult: .wifiProvisionResult,
        ]
        for type in W.ControlType.allCases {
            XCTAssertEqual(PacketType(rawValue: type.rawValue), wired[type], "control type \(type)")
        }
    }

    func testPreface() {
        for test in cases("preface") {
            let name = test["name"] as! String
            let want = test["expect"] as! [String: Any]
            let bytes = hex(test["bytes"])
            if want["result"] as! String == "ok" {
                let features = UInt16(want["features"] as! Int)
                XCTAssertEqual(try? W.parsePreface(bytes),
                               W.Preface(version: UInt16(want["version"] as! Int), features: features), name)
                if test["canonical"] as? Bool == true {
                    XCTAssertEqual(W.preface(features: features), bytes, name)
                }
            } else {
                XCTAssertThrowsError(try W.parsePreface(bytes), name) { error in
                    XCTAssertEqual((error as? W.Failure)?.code, want["result"] as? String, name)
                }
            }
        }
    }

    func testFrames() throws {
        for test in cases("frames") {
            let name = test["name"] as! String
            let stream = InputStream(data: hex(test["stream"]))
            stream.open()
            defer { stream.close() }
            func read(_ count: Int) -> Data? {
                var buffer = [UInt8](repeating: 0, count: count)
                var filled = 0
                while filled < count {
                    let n = buffer.withUnsafeMutableBufferPointer {
                        stream.read($0.baseAddress! + filled, maxLength: count - filled)
                    }
                    if n <= 0 { return nil }
                    filled += n
                }
                return Data(buffer)
            }
            func frame() throws -> Data? {
                guard let header = read(4) else { return nil }
                let length = header.reversed().reduce(UInt32(0)) { $0 << 8 | UInt32($1) }
                return read(try W.checkFrameLength(length))
            }
            for want in test["expect"] as! [[String: Int]] {
                XCTAssertEqual(try frame()?.count, want["bodyLength"], name)
            }
            if test["end"] as! String == "reject" {
                XCTAssertThrowsError(try frame(), name)
            } else {
                XCTAssertNil(try frame(), name)
            }
        }
    }

    func testMessages() {
        for test in cases("messages") {
            let name = test["name"] as! String
            let body = hex(test["body"])
            guard let want = test["expect"] as? [String: Any] else {
                XCTAssertThrowsError(try W.parseMessage(body), name)
                continue
            }
            XCTAssertEqual(try? W.parseMessage(body), object(want), name)
            if test["canonical"] as? Bool == true {
                var framed = Data()
                for shift in stride(from: 0, to: 32, by: 8) { framed.append(UInt8(body.count >> shift & 0xFF)) }
                XCTAssertEqual(try? W.encodeMessage(object(want)), framed + body, name)
            }
        }
    }

    func testPinProofs() throws {
        for item in cases("pinProofs") {
            let proof = try W.pinMAC(code: item["code"] as! String, pin: b64(item["pin"]),
                                     peerID: b64(item["peerId"]), sessionID: b64(item["sessionId"]),
                                     nonce: b64(item["nonce"]))
            XCTAssertEqual(proof, b64(item["mac"]))
        }
    }

    func testProofs() throws {
        func verify(_ test: [String: Any], mac: Data) throws -> Bool {
            try W.verifyProof(secret: b64(test["secret"]), pin: b64(test["pin"]), peerID: b64(test["peerId"]),
                              sessionID: b64(test["sessionId"]), nonce: b64(test["nonce"]), mac: mac)
        }
        for test in cases("proofs") {
            let name = test["name"] as! String
            let transcript = try W.proofTranscript(
                pin: b64(test["pin"]), peerID: b64(test["peerId"]), sessionID: b64(test["sessionId"]),
                nonce: b64(test["nonce"]))
            XCTAssertEqual(transcript, hex(test["transcript"]), name)
            let mac = try W.proofMAC(
                secret: b64(test["secret"]), pin: b64(test["pin"]), peerID: b64(test["peerId"]),
                sessionID: b64(test["sessionId"]), nonce: b64(test["nonce"]))
            XCTAssertEqual(W.base64url(mac), test["mac"] as? String, name)
            XCTAssertTrue(try verify(test, mac: mac), name)
        }
        let base = cases("proofs")[0]
        for test in cases("proofMismatches") {
            var changed = base
            changed[test["field"] as! String] = test["value"]
            XCTAssertFalse(try verify(changed, mac: b64(changed["mac"])), test["name"] as! String)
        }
    }

    func testSpkiPin() throws {
        let v = Self.vectors["spkiPin"] as! [String: Any]
        let der = hex(v["certificate"])
        XCTAssertEqual(try W.certificateSPKI(der), hex(v["spki"]))
        XCTAssertEqual(W.base64url(try W.spkiPin(certificateDER: der)), v["pin"] as? String)
        XCTAssertThrowsError(try W.spkiPin(certificateDER: der.dropLast()))
        XCTAssertThrowsError(try W.spkiPin(certificateDER: der.prefix(40)))
        // Security.framework parses the same certificate and yields the same key.
        let certificate = try XCTUnwrap(SecCertificateCreateWithData(nil, der as CFData))
        let key = try XCTUnwrap(SecCertificateCopyKey(certificate))
        let point = try XCTUnwrap(SecKeyCopyExternalRepresentation(key, nil)) as Data
        XCTAssertEqual(try W.certificateSPKI(der).suffix(65), point)
    }

    func testInvitations() {
        for test in cases("invitations") {
            let name = test["name"] as! String
            let text = test["text"] as! String
            let now = UInt64(test["now"] as! Int)
            let want = test["expect"] as! [String: Any]
            if let error = want["error"] as? String {
                XCTAssertThrowsError(try W.parseInvitation(text, now: now), name) { failure in
                    if error != "invalid" { XCTAssertEqual((failure as? W.Failure)?.code, error, name) }
                }
                continue
            }
            guard let got = try? W.parseInvitation(text, now: now) else {
                XCTFail("\(name): rejected")
                continue
            }
            XCTAssertEqual(W.base64url(got.id), want["id"] as? String, name)
            XCTAssertEqual(W.base64url(got.token), want["token"] as? String, name)
            XCTAssertEqual(W.base64url(got.pin), want["pin"] as? String, name)
            let endpoints = (want["endpoints"] as! [[String: Any]]).map {
                W.Endpoint(host: $0["host"] as! String, port: UInt16($0["port"] as! Int))
            }
            XCTAssertEqual(got.endpoints, endpoints, name)
            XCTAssertEqual(got.expires, UInt64(want["exp"] as! Int), name)
            XCTAssertEqual(got.label, want["label"] as? String, name)
            if test["canonical"] as? Bool == true {
                XCTAssertEqual(try? W.encodeInvitation(got), text, name)
            }
        }
    }

    func testDiscovery() {
        for test in cases("discovery") {
            let name = test["name"] as! String
            let bytes = hex(test["bytes"])
            let got = W.Discovery(datagram: bytes)
            guard let want = test["expect"] as? [String: Any] else {
                XCTAssertNil(got, name)
                continue
            }
            guard let got else {
                XCTFail("\(name): ignored")
                continue
            }
            let kinds: [String: W.Discovery.Kind] = ["probe": .probe, "announce": .announce, "reply": .reply]
            XCTAssertEqual(got.kind, kinds[want["kind"] as! String], name)
            XCTAssertEqual(got.requestID, hex(want["requestId"]), name)
            XCTAssertEqual(got.pairingOpen, want["pairingOpen"] as? Bool, name)
            if got.kind != .probe {
                XCTAssertEqual(Int(got.tcpPort), want["tcpPort"] as? Int, name)
                XCTAssertEqual(got.hostHint, hex(want["hostHint"]), name)
                XCTAssertEqual(got.label, want["label"] as? String, name)
            }
            if test["canonical"] as? Bool == true { XCTAssertEqual(got.serialized, bytes, name) }
        }
    }

    func testControls() throws {
        for test in cases("controls") {
            let name = test["name"] as! String
            let body = hex(test["body"])
            let want = test["expect"] as? [String: Any]
            let canonical = test["canonical"] as? Bool == true
            switch W.ControlType(rawValue: UInt8(test["type"] as! Int))! {
            case .ping, .pong:
                let got = W.parsePing(body)
                XCTAssertEqual(got.map { [Int($0.seq), Int($0.timeMicros)] },
                               want.map { [$0["seq"] as! Int, $0["timeMicros"] as! Int] }, name)
                if canonical, let got { XCTAssertEqual(W.serialize(got), body, name) }
            case .recvReport:
                let got = W.parseRecvReport(body)
                let fields = got.map {
                    [Int($0.lastPtsMicros), Int($0.framesReceived), Int($0.framesDecoded),
                     Int($0.bytesReceived), Int($0.decoderBacklog), Int($0.intervalMillis)]
                }
                let keys = ["lastPtsMicros", "framesReceived", "framesDecoded", "bytesReceived",
                            "decoderBacklog", "intervalMillis"]
                XCTAssertEqual(fields, want.map { w in keys.map { w[$0] as! Int } }, name)
            case .wifiOffer:
                let got = W.parseWifiOffer(body)
                XCTAssertEqual(got, want?["label"] as? String, name)
                if canonical, let got { XCTAssertEqual(try W.serializeWifiOffer(label: got), body, name) }
            case .wifiProvision:
                let got = W.parseWifiProvision(body)
                guard let want else {
                    XCTAssertNil(got, name)
                    continue
                }
                let endpoints = (want["endpoints"] as! [[String: Any]]).map {
                    W.Endpoint(host: $0["host"] as! String, port: UInt16($0["port"] as! Int))
                }
                let expected = W.Provision(
                    pin: b64(want["pin"]), peerID: b64(want["peerId"]), secret: b64(want["secret"]),
                    label: want["label"] as! String, endpoints: endpoints)
                XCTAssertEqual(got, expected, name)
                if canonical { XCTAssertEqual(try W.serialize(expected), body, name) }
            case .wifiProvisionResult:
                let got = W.parseWifiProvisionResult(body)
                XCTAssertEqual(got.map { [W.base64url($0.peerID), String($0.status.rawValue)] },
                               want.map { [$0["peerId"] as! String, String($0["status"] as! Int)] }, name)
                if canonical, let got { XCTAssertEqual(W.serialize(got), body, name) }
            }
        }
    }
}
