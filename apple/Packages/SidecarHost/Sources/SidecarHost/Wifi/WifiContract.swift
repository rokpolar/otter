import CommonCrypto
import CryptoKit
import Foundation

/// Wi-Fi network contract v1 codecs (docs/WIFI-PROTOCOL.md, protocol/vectors/wifi_v1.json).
///
/// Pure value code: nothing here opens connections or touches the Keychain. The Python
/// (`otter_sidecar/network/contract.py`) and Kotlin (`WifiContract.kt`) codecs follow the same rules.
enum WifiContract {
    static let networkVersion: UInt16 = 1
    static let prefaceMagic = Data("OTWF".utf8)
    static let prefaceSize = 8
    static let featureHeartbeat: UInt16 = 0x0001
    static let featureRecvReport: UInt16 = 0x0002
    static let knownFeatures: UInt16 = featureHeartbeat | featureRecvReport

    static let maxAuthMessage = 16 * 1024
    static let maxSafeInteger: UInt64 = (1 << 53) - 1
    static let maxLabelBytes = 64
    static let maxEndpoints = 8
    static let maxEndpointChars = 47
    static let maxRetryAfterMs: UInt64 = 600_000

    static let proofDomain = Data("otter-wifi-proof-v1\u{0}".utf8)
    static let invitationPrefix = "otter-pair:"
    static let maxInvitationJSON = 1024
    static let expirySkewSeconds: UInt64 = 300

    static let preferredTCPPort: UInt16 = 27184
    static let discoveryGroup = "224.0.0.184"
    static let discoveryPort: UInt16 = 27185
    static let discoveryMagic = Data("OTDC".utf8)
    static let maxDiscoveryDatagram = 512

    enum ControlType: UInt8, CaseIterable {
        case ping = 0x12
        case pong = 0x13
        case recvReport = 0x14
        case wifiOffer = 0x15
        case wifiProvision = 0x16
        case wifiProvisionResult = 0x17
    }

    static let errorCodes: Set<String> = [
        "busy", "incompatible_version", "revoked", "invalid_token", "expired_invitation",
        "invalid_proof", "protocol_error", "rate_limited", "rejected",
    ]

    /// Contract violation. `code` is the wire error code, or "not_otter" for a foreign preface.
    struct Failure: Error, Equatable {
        let code: String
        let reason: String
        init(_ reason: String, code: String = "protocol_error") {
            self.reason = reason
            self.code = code
        }
    }

    // MARK: Preface

    struct Preface: Equatable {
        let version: UInt16
        let features: UInt16
    }

    static func preface(features: UInt16) -> Data {
        var data = prefaceMagic
        data.appendLE(networkVersion)
        data.appendLE(features & knownFeatures)
        return data
    }

    static func parsePreface(_ data: Data) throws -> Preface {
        let bytes = [UInt8](data)
        guard bytes.count == prefaceSize, Data(bytes[0..<4]) == prefaceMagic else {
            throw Failure("not an Otter peer", code: "not_otter")
        }
        let version = UInt16(bytes[4]) | UInt16(bytes[5]) << 8
        let features = UInt16(bytes[6]) | UInt16(bytes[7]) << 8
        guard version == networkVersion else {
            throw Failure("network version \(version)", code: "incompatible_version")
        }
        return Preface(version: version, features: features & knownFeatures)
    }

    // MARK: Canonical base64url

    static func base64url(_ data: Data) -> String {
        data.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    /// Unpadded RFC 4648 section 5; rejects padding, other alphabets and non-zero spare bits.
    static func decodeBase64url(_ text: String, size: Int? = nil) throws -> Data {
        let allowed = Set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_".utf8)
        guard text.utf8.allSatisfy(allowed.contains), text.utf8.count % 4 != 1 else {
            throw Failure("invalid base64url")
        }
        let standard = text.replacingOccurrences(of: "-", with: "+")
            .replacingOccurrences(of: "_", with: "/")
        let padded = standard + String(repeating: "=", count: (4 - standard.utf8.count % 4) % 4)
        guard let data = Data(base64Encoded: padded), base64url(data) == text else {
            throw Failure("non-canonical base64url")
        }
        if let size, data.count != size { throw Failure("expected \(size) bytes") }
        return data
    }

    // MARK: Strict JSON subset

    /// A value allowed in the auth JSON subset.
    enum JSON: Equatable {
        case string(String)
        case integer(UInt64)
        case bool(Bool)
        case strings([String])
    }

    typealias Object = [String: JSON]

    /// One object of string, non-negative integer, boolean or string-array values; valid UTF-8
    /// without BOM; no duplicate keys; no floats, null, nesting, or trailing bytes.
    static func parseObject(_ data: Data) throws -> Object {
        var parser = StrictJSONParser(bytes: [UInt8](data))
        return try parser.parseDocument()
    }

    /// Sender form: sorted keys, no whitespace, raw UTF-8.
    static func canonicalJSON(_ object: Object) -> Data {
        func quote(_ text: String) -> String {
            var out = "\""
            for scalar in text.unicodeScalars {
                switch scalar {
                case "\"": out += "\\\""
                case "\\": out += "\\\\"
                case "\u{8}": out += "\\b"
                case "\u{C}": out += "\\f"
                case "\n": out += "\\n"
                case "\r": out += "\\r"
                case "\t": out += "\\t"
                case _ where scalar.value < 0x20: out += String(format: "\\u%04x", scalar.value)
                default: out.unicodeScalars.append(scalar)
                }
            }
            return out + "\""
        }
        let members = object.keys.sorted { Array($0.utf8).lexicographicallyPrecedes(Array($1.utf8)) }
            .map { key -> String in
                let value: String
                switch object[key]! {
                case .string(let text): value = quote(text)
                case .integer(let number): value = String(number)
                case .bool(let flag): value = flag ? "true" : "false"
                case .strings(let items): value = "[" + items.map(quote).joined(separator: ",") + "]"
                }
                return quote(key) + ":" + value
            }
        return Data(("{" + members.joined(separator: ",") + "}").utf8)
    }

    // MARK: Field rules

    static func checkLabel(_ value: JSON?) throws -> String {
        guard case .string(let text)? = value else { throw Failure("invalid label") }
        return try checkLabel(text)
    }

    @discardableResult
    static func checkLabel(_ text: String) throws -> String {
        let size = text.utf8.count
        let control = text.unicodeScalars.contains { $0.value < 0x20 || (0x7F...0x9F).contains($0.value) }
        guard (1...maxLabelBytes).contains(size), !control else { throw Failure("invalid label") }
        return text
    }

    struct Endpoint: Equatable, CustomStringConvertible {
        let host: String
        let port: UInt16
        var description: String { host.contains(":") ? "[\(host)]:\(port)" : "\(host):\(port)" }
    }

    static func parseEndpoint(_ text: String) throws -> Endpoint {
        let failure = Failure("invalid endpoint")
        guard (1...maxEndpointChars).contains(text.utf8.count), text.allSatisfy(\.isASCII) else {
            throw failure
        }
        let host: Substring
        let port: Substring
        if text.hasPrefix("[") {
            guard let close = text.range(of: "]:") else { throw failure }
            host = text[text.index(after: text.startIndex)..<close.lowerBound]
            port = text[close.upperBound...]
            guard isIPv6(host) else { throw failure }
        } else {
            guard let colon = text.lastIndex(of: ":") else { throw failure }
            host = text[..<colon]
            port = text[text.index(after: colon)...]
            guard isIPv4(host) else { throw failure }
        }
        guard isDecimal(port, maxDigits: 5), let value = Int(port), (1...65535).contains(value) else {
            throw failure
        }
        return Endpoint(host: String(host), port: UInt16(value))
    }

    private static func isDecimal(_ text: Substring, maxDigits: Int) -> Bool {
        guard (1...maxDigits).contains(text.count), text.allSatisfy({ ("0"..."9").contains($0) }) else {
            return false
        }
        return text == "0" || text.first != "0"
    }

    private static func isIPv4(_ text: Substring) -> Bool {
        let parts = text.split(separator: ".", omittingEmptySubsequences: false)
        return parts.count == 4 && parts.allSatisfy { isDecimal($0, maxDigits: 3) && Int($0)! <= 255 }
    }

    private static func isIPv6(_ text: Substring) -> Bool {
        func groups(_ side: Substring) -> Int? {
            if side.isEmpty { return 0 }
            let parts = side.split(separator: ":", omittingEmptySubsequences: false)
            let hex = parts.allSatisfy { part in
                (1...4).contains(part.count) && part.allSatisfy(\.isHexDigit)
            }
            return hex ? parts.count : nil
        }
        let pieces = text.components(separatedBy: "::")
        switch pieces.count {
        case 1: return groups(text) == 8
        case 2:
            guard let left = groups(Substring(pieces[0])), let right = groups(Substring(pieces[1])) else {
                return false
            }
            return left + right <= 7
        default: return false
        }
    }

    // MARK: Authentication messages

    enum FieldKind {
        case bytes(Int)
        case label
        case code
        case integer(max: UInt64)
    }

    static let schemas: [String: [String: FieldKind]] = [
        "pin_pair_start": ["peer_id": .bytes(16)],
        "pin_pair_request": ["peer_id": .bytes(16), "mac": .bytes(32), "secret": .bytes(32), "label": .label],
        "pair_request": [
            "invitation_id": .bytes(16), "token": .bytes(32), "peer_id": .bytes(16),
            "secret": .bytes(32), "label": .label,
        ],
        "pair_pending": [:],
        "pair_accepted": [:],
        "connect_request": ["peer_id": .bytes(16)],
        "challenge": ["session_id": .bytes(16), "nonce": .bytes(32)],
        "proof": ["mac": .bytes(32)],
        "session_ready": [:],
        "error": ["code": .code],
    ]
    static let optionalFields: [String: [String: FieldKind]] = [
        "error": ["retry_after_ms": .integer(max: maxRetryAfterMs)]
    ]

    static func checkField(_ kind: FieldKind, _ value: JSON) throws {
        switch kind {
        case .label: _ = try checkLabel(value)
        case .code:
            guard case .string(let code) = value, errorCodes.contains(code) else {
                throw Failure("unknown error code")
            }
        case .bytes(let size):
            guard case .string(let text) = value else { throw Failure("invalid base64url") }
            _ = try decodeBase64url(text, size: size)
        case .integer(let max):
            guard case .integer(let number) = value, number <= max else {
                throw Failure("integer out of range")
            }
        }
    }

    /// Checks version, type and the exact field set. Binary fields stay base64url strings.
    @discardableResult
    static func validateMessage(_ object: Object) throws -> Object {
        guard case .integer(let version)? = object["v"] else { throw Failure("missing version") }
        guard version == UInt64(networkVersion) else {
            throw Failure("message version \(version)", code: "incompatible_version")
        }
        guard case .string(let type)? = object["type"], let required = schemas[type] else {
            throw Failure("unknown message type")
        }
        let optional = optionalFields[type] ?? [:]
        let keys = Set(object.keys).subtracting(["v", "type"])
        guard Set(required.keys).isSubset(of: keys),
              keys.isSubset(of: Set(required.keys).union(optional.keys))
        else { throw Failure("unexpected field set") }
        for key in keys {
            try checkField(required[key] ?? optional[key]!, object[key]!)
        }
        return object
    }

    static func parseMessage(_ body: Data) throws -> Object {
        guard (1...maxAuthMessage).contains(body.count) else { throw Failure("message size") }
        return try validateMessage(parseObject(body))
    }

    /// Validates and frames one message: u32 little-endian length + canonical JSON.
    static func encodeMessage(_ object: Object) throws -> Data {
        let body = canonicalJSON(try validateMessage(object))
        guard body.count <= maxAuthMessage else { throw Failure("message size") }
        var framed = Data()
        framed.appendLE(UInt32(body.count))
        return framed + body
    }

    static func message(_ type: String, _ fields: Object = [:]) -> Object {
        fields.merging(["v": .integer(UInt64(networkVersion)), "type": .string(type)]) { $1 }
    }

    static func checkFrameLength(_ length: UInt32) throws -> Int {
        guard (1...UInt32(maxAuthMessage)).contains(length) else { throw Failure("auth frame length") }
        return Int(length)
    }

    // MARK: Reconnection proof

    static func proofTranscript(pin: Data, peerID: Data, sessionID: Data, nonce: Data) throws -> Data {
        guard pin.count == 32, peerID.count == 16, sessionID.count == 16, nonce.count == 32 else {
            throw Failure("proof input size")
        }
        var data = proofDomain
        data.appendLE(networkVersion)
        return data + pin + peerID + sessionID + nonce
    }

    static func pinMAC(code: String, pin: Data, peerID: Data, sessionID: Data, nonce: Data) throws -> Data {
        guard code.utf8.count == 6, code.utf8.allSatisfy({ (48...57).contains($0) }) else {
            throw Failure("invalid PIN format")
        }
        let fields = try proofTranscript(pin: pin, peerID: peerID, sessionID: sessionID, nonce: nonce)
        let salt = Array("otter-wifi-pin-v1\u{0}".utf8) + fields.dropFirst(proofDomain.count)
        var result = [UInt8](repeating: 0, count: 32)
        let status = code.withCString { password in
            CCKeyDerivationPBKDF(CCPBKDFAlgorithm(kCCPBKDF2), password, 6, Array(salt), salt.count,
                                  CCPseudoRandomAlgorithm(kCCPRFHmacAlgSHA256), 100_000, &result, 32)
        }
        guard status == kCCSuccess else { throw Failure("PIN derivation failed") }
        return Data(result)
    }

    static func proofMAC(secret: Data, pin: Data, peerID: Data, sessionID: Data, nonce: Data) throws -> Data {
        guard secret.count == 32 else { throw Failure("secret size") }
        let transcript = try proofTranscript(pin: pin, peerID: peerID, sessionID: sessionID, nonce: nonce)
        return Data(HMAC<SHA256>.authenticationCode(for: transcript, using: SymmetricKey(data: secret)))
    }

    /// Constant-time comparison (CryptoKit).
    static func verifyProof(
        secret: Data, pin: Data, peerID: Data, sessionID: Data, nonce: Data, mac: Data
    ) throws -> Bool {
        guard secret.count == 32 else { throw Failure("secret size") }
        let transcript = try proofTranscript(pin: pin, peerID: peerID, sessionID: sessionID, nonce: nonce)
        return HMAC<SHA256>.isValidAuthenticationCode(
            mac, authenticating: transcript, using: SymmetricKey(data: secret))
    }

    // MARK: SPKI pin

    /// DER SubjectPublicKeyInfo of an X.509 certificate.
    static func certificateSPKI(_ der: Data) throws -> Data {
        let bytes = [UInt8](der)
        let certificate = try DERReader.elements(bytes, 0, bytes.count)
        guard certificate.count == 1, certificate[0].tag == 0x30 else { throw Failure("not a certificate") }
        let outer = try DERReader.elements(bytes, certificate[0].contentStart, certificate[0].end)
        guard let tbs = outer.first, tbs.tag == 0x30 else { throw Failure("not a certificate") }
        let fields = try DERReader.elements(bytes, tbs.contentStart, tbs.end)
        let index = fields.first?.tag == 0xA0 ? 6 : 5
        guard fields.count > index, fields[index].tag == 0x30 else {
            throw Failure("no SubjectPublicKeyInfo")
        }
        return Data(bytes[fields[index].start..<fields[index].end])
    }

    static func spkiPin(certificateDER der: Data) throws -> Data {
        Data(SHA256.hash(data: try certificateSPKI(der)))
    }

    // MARK: Invitations

    struct Invitation: Equatable {
        let id: Data
        let token: Data
        let pin: Data
        let endpoints: [Endpoint]
        let expires: UInt64
        let label: String
    }

    static func encodeInvitation(_ invitation: Invitation) throws -> String {
        let object: Object = [
            "v": .integer(UInt64(networkVersion)), "type": .string("invitation"),
            "id": .string(base64url(invitation.id)), "token": .string(base64url(invitation.token)),
            "pin": .string(base64url(invitation.pin)),
            "endpoints": .strings(invitation.endpoints.map(\.description)),
            "exp": .integer(invitation.expires), "label": .string(invitation.label),
        ]
        let text = invitationPrefix + base64url(canonicalJSON(object))
        _ = try parseInvitation(text, now: invitation.expires)  // self-check
        return text
    }

    /// Tablet-side parsing (kept here for vectors and tooling). The host stays authoritative.
    static func parseInvitation(_ raw: String, now: UInt64) throws -> Invitation {
        let text = raw.trimmingCharacters(in: CharacterSet(charactersIn: " \t\r\n"))
        guard text.hasPrefix(invitationPrefix) else { throw Failure("not an otter-pair string") }
        let encoded = String(text.dropFirst(invitationPrefix.count))
        guard !encoded.isEmpty, encoded.utf8.count <= (maxInvitationJSON * 4 + 2) / 3 else {
            throw Failure("invitation size")
        }
        let object = try parseObject(decodeBase64url(encoded))
        guard object["v"] == .integer(UInt64(networkVersion)) else { throw Failure("invitation version") }
        guard object["type"] == .string("invitation") else { throw Failure("not an invitation") }
        let expected: Set<String> = ["v", "type", "id", "token", "pin", "endpoints", "exp", "label"]
        guard Set(object.keys) == expected else { throw Failure("unexpected field set") }
        func bytes(_ key: String, _ size: Int) throws -> Data {
            guard case .string(let text)? = object[key] else { throw Failure("invalid base64url") }
            return try decodeBase64url(text, size: size)
        }
        guard case .strings(let endpoints)? = object["endpoints"],
              (1...maxEndpoints).contains(endpoints.count)
        else { throw Failure("endpoint count") }
        guard case .integer(let expires)? = object["exp"] else { throw Failure("integer out of range") }
        let invitation = Invitation(
            id: try bytes("id", 16), token: try bytes("token", 32), pin: try bytes("pin", 32),
            endpoints: try endpoints.map(parseEndpoint), expires: expires,
            label: try checkLabel(object["label"]))
        if now > expires + expirySkewSeconds {
            throw Failure("invitation expired", code: "expired_invitation")
        }
        return invitation
    }

    // MARK: UDP discovery

    struct Discovery: Equatable {
        enum Kind: UInt8 {
            case probe = 1
            case announce = 2
            case reply = 3
        }

        let kind: Kind
        let requestID: Data
        var pairingOpen = false
        var tcpPort: UInt16 = 0
        var hostHint = Data()
        var label = ""

        var serialized: Data {
            var data = discoveryMagic
            data.append(contentsOf: [UInt8(networkVersion), kind.rawValue,
                                     kind != .probe && pairingOpen ? 1 : 0, 0])
            data.append(requestID)
            guard kind != .probe else { return data }
            data.appendLE(tcpPort)
            data.append(hostHint)
            data.append(UInt8(label.utf8.count))
            data.append(Data(label.utf8))
            return data
        }

        /// Returns nil for anything a receiver must silently ignore.
        init?(datagram: Data) {
            let b = [UInt8](datagram)
            guard (16...maxDiscoveryDatagram).contains(b.count), Data(b[0..<4]) == discoveryMagic,
                  b[4] == UInt8(networkVersion), let kind = Kind(rawValue: b[5])
            else { return nil }
            self.kind = kind
            requestID = Data(b[8..<16])
            guard kind != .probe else { return }
            guard b.count >= 27 else { return nil }
            let port = UInt16(b[16]) | UInt16(b[17]) << 8
            let size = Int(b[26])
            guard port != 0, 27 + size <= b.count,
                  let label = String(bytes: b[27..<27 + size], encoding: .utf8),
                  Data(label.utf8) == Data(b[27..<27 + size]),
                  (try? checkLabel(label)) != nil
            else { return nil }
            pairingOpen = b[6] & 1 != 0
            tcpPort = port
            hostHint = Data(b[18..<26])
            self.label = label
        }

        init(kind: Kind, requestID: Data, pairingOpen: Bool = false, tcpPort: UInt16 = 0,
             hostHint: Data = Data(), label: String = "") {
            self.kind = kind
            self.requestID = requestID
            self.pairingOpen = pairingOpen
            self.tcpPort = tcpPort
            self.hostHint = hostHint
            self.label = label
        }
    }

    // MARK: Optional control packets

    struct Ping: Equatable {
        let seq: UInt32
        let timeMicros: UInt64
    }

    struct RecvReport: Equatable {
        let lastPtsMicros: UInt64
        let framesReceived: UInt32
        let framesDecoded: UInt32
        let bytesReceived: UInt32
        let decoderBacklog: UInt16
        let intervalMillis: UInt16
    }

    struct Provision: Equatable {
        let pin: Data
        let peerID: Data
        let secret: Data
        let label: String
        let endpoints: [Endpoint]
    }

    struct ProvisionResult: Equatable {
        enum Status: UInt8 {
            case stored = 0
            case declined = 1
            case storageUnavailable = 2
        }

        let peerID: Data
        let status: Status
    }

    /// PING and PONG share one body; PONG echoes the PING's first 12 bytes.
    static func parsePing(_ body: Data) -> Ping? {
        var r = BodyCursor(body)
        guard let seq: UInt32 = r.le(), let time: UInt64 = r.le() else { return nil }
        return Ping(seq: seq, timeMicros: time)
    }

    static func serialize(_ ping: Ping) -> Data {
        var d = Data()
        d.appendLE(ping.seq)
        d.appendLE(ping.timeMicros)
        return d
    }

    static func parseRecvReport(_ body: Data) -> RecvReport? {
        var r = BodyCursor(body)
        guard let pts: UInt64 = r.le(), let received: UInt32 = r.le(), let decoded: UInt32 = r.le(),
              let bytes: UInt32 = r.le(), let backlog: UInt16 = r.le(), let interval: UInt16 = r.le()
        else { return nil }
        return RecvReport(lastPtsMicros: pts, framesReceived: received, framesDecoded: decoded,
                          bytesReceived: bytes, decoderBacklog: backlog, intervalMillis: interval)
    }

    static func parseWifiOffer(_ body: Data) -> String? {
        var r = BodyCursor(body)
        guard r.le() as UInt16? == 1 else { return nil }
        return r.label()
    }

    static func serializeWifiOffer(label: String) throws -> Data {
        var d = Data()
        d.appendLE(UInt16(1))
        try d.appendLabel(label)
        return d
    }

    static func parseWifiProvision(_ body: Data) -> Provision? {
        var r = BodyCursor(body)
        guard r.le() as UInt16? == 1, let pin = r.take(32), let peer = r.take(16),
              let secret = r.take(32), let label = r.label(), let count = r.take(1)?.first,
              (1...UInt8(maxEndpoints)).contains(count)
        else { return nil }
        var endpoints: [Endpoint] = []
        for _ in 0..<count {
            guard let size = r.take(1)?.first, let raw = r.take(Int(size)),
                  let text = String(data: raw, encoding: .ascii),
                  let endpoint = try? parseEndpoint(text)
            else { return nil }
            endpoints.append(endpoint)
        }
        return Provision(pin: pin, peerID: peer, secret: secret, label: label, endpoints: endpoints)
    }

    static func serialize(_ provision: Provision) throws -> Data {
        guard provision.pin.count == 32, provision.peerID.count == 16, provision.secret.count == 32,
              (1...maxEndpoints).contains(provision.endpoints.count)
        else { throw Failure("provision fields") }
        var d = Data()
        d.appendLE(UInt16(1))
        d.append(provision.pin + provision.peerID + provision.secret)
        try d.appendLabel(provision.label)
        d.append(UInt8(provision.endpoints.count))
        for endpoint in provision.endpoints {
            let text = try parseEndpoint(endpoint.description).description
            d.append(UInt8(text.utf8.count))
            d.append(Data(text.utf8))
        }
        return d
    }

    static func parseWifiProvisionResult(_ body: Data) -> ProvisionResult? {
        var r = BodyCursor(body)
        guard r.le() as UInt16? == 1, let peer = r.take(16), let raw = r.take(1)?.first,
              let status = ProvisionResult.Status(rawValue: raw)
        else { return nil }
        return ProvisionResult(peerID: peer, status: status)
    }

    static func serialize(_ result: ProvisionResult) -> Data {
        var d = Data()
        d.appendLE(UInt16(1))
        d.append(result.peerID)
        d.append(result.status.rawValue)
        return d
    }
}

// MARK: - Helpers

private struct BodyCursor {
    private let bytes: [UInt8]
    private var offset = 0

    init(_ data: Data) { bytes = [UInt8](data) }

    mutating func take(_ count: Int) -> Data? {
        guard count >= 0, offset + count <= bytes.count else { return nil }
        defer { offset += count }
        return Data(bytes[offset..<offset + count])
    }

    mutating func le<T: FixedWidthInteger>() -> T? {
        guard let raw = take(MemoryLayout<T>.size) else { return nil }
        return raw.reversed().reduce(T.zero) { $0 << 8 | T($1) }
    }

    mutating func label() -> String? {
        guard let size = take(1)?.first, let raw = take(Int(size)),
              let text = String(data: raw, encoding: .utf8), Data(text.utf8) == raw,
              (try? WifiContract.checkLabel(text)) != nil
        else { return nil }
        return text
    }
}

private enum DERReader {
    struct Element {
        let tag: UInt8
        let start: Int
        let contentStart: Int
        let end: Int
    }

    static func elements(_ b: [UInt8], _ start: Int, _ end: Int) throws -> [Element] {
        var result: [Element] = []
        var i = start
        while i < end {
            guard i + 2 <= end else { throw WifiContract.Failure("truncated DER") }
            var length = Int(b[i + 1])
            var header = 2
            if length >= 0x80 {
                let count = length & 0x7F
                guard (1...3).contains(count), i + 2 + count <= end else {
                    throw WifiContract.Failure("bad DER length")
                }
                length = b[(i + 2)..<(i + 2 + count)].reduce(0) { $0 << 8 | Int($1) }
                header += count
            }
            guard i + header + length <= end else { throw WifiContract.Failure("truncated DER") }
            result.append(Element(tag: b[i], start: i, contentStart: i + header, end: i + header + length))
            i += header + length
        }
        return result
    }
}

private struct StrictJSONParser {
    let bytes: [UInt8]
    var i = 0

    private func fail(_ reason: String) -> WifiContract.Failure { WifiContract.Failure(reason) }

    mutating func parseDocument() throws -> WifiContract.Object {
        try validateUTF8()
        if bytes.starts(with: [0xEF, 0xBB, 0xBF]) { throw fail("byte order mark") }
        skipSpace()
        guard next() == UInt8(ascii: "{") else { throw fail("not an object") }
        var object: WifiContract.Object = [:]
        skipSpace()
        if peek() == UInt8(ascii: "}") {
            i += 1
        } else {
            while true {
                skipSpace()
                guard peek() == UInt8(ascii: "\"") else { throw fail("expected key") }
                let key = try string()
                skipSpace()
                guard next() == UInt8(ascii: ":") else { throw fail("expected colon") }
                skipSpace()
                let value = try value()
                guard object.updateValue(value, forKey: key) == nil else { throw fail("duplicate key") }
                skipSpace()
                switch next() {
                case UInt8(ascii: ","): continue
                case UInt8(ascii: "}"): break
                default: throw fail("expected comma")
                }
                break
            }
        }
        skipSpace()
        guard i == bytes.count else { throw fail("trailing bytes") }
        return object
    }

    private func peek() -> UInt8? { i < bytes.count ? bytes[i] : nil }

    private mutating func next() -> UInt8? {
        defer { i += 1 }
        return peek()
    }

    private mutating func skipSpace() {
        while let c = peek(), c == 0x20 || c == 0x09 || c == 0x0A || c == 0x0D { i += 1 }
    }

    private mutating func value() throws -> WifiContract.JSON {
        switch peek() {
        case UInt8(ascii: "\""): return .string(try string())
        case UInt8(ascii: "["):
            i += 1
            var items: [String] = []
            skipSpace()
            if peek() == UInt8(ascii: "]") {
                i += 1
                return .strings(items)
            }
            while true {
                skipSpace()
                guard peek() == UInt8(ascii: "\"") else { throw fail("arrays hold strings only") }
                items.append(try string())
                skipSpace()
                switch next() {
                case UInt8(ascii: ","): continue
                case UInt8(ascii: "]"): return .strings(items)
                default: throw fail("expected comma")
                }
            }
        case UInt8(ascii: "t"): try literal("true"); return .bool(true)
        case UInt8(ascii: "f"): try literal("false"); return .bool(false)
        case let c? where (UInt8(ascii: "0")...UInt8(ascii: "9")).contains(c): return .integer(try integer())
        default: throw fail("unsupported value type")
        }
    }

    private mutating func literal(_ word: String) throws {
        let w = Array(word.utf8)
        guard i + w.count <= bytes.count, Array(bytes[i..<i + w.count]) == w else {
            throw fail("invalid literal")
        }
        i += w.count
    }

    private mutating func integer() throws -> UInt64 {
        let start = i
        var value: UInt64 = 0
        while let c = peek(), (UInt8(ascii: "0")...UInt8(ascii: "9")).contains(c) {
            value = value * 10 + UInt64(c - UInt8(ascii: "0"))
            guard value <= WifiContract.maxSafeInteger else { throw fail("integer out of range") }
            i += 1
        }
        if bytes[start] == UInt8(ascii: "0"), i - start > 1 { throw fail("leading zero") }
        if let c = peek(), c == UInt8(ascii: ".") || c == UInt8(ascii: "e") || c == UInt8(ascii: "E") {
            throw fail("non-integer number")
        }
        return value
    }

    private mutating func hex4() throws -> UInt32 {
        guard i + 4 <= bytes.count, let text = String(bytes: bytes[i..<i + 4], encoding: .ascii),
              text.allSatisfy(\.isHexDigit), let value = UInt32(text, radix: 16)
        else { throw fail("bad escape") }
        i += 4
        return value
    }

    private mutating func string() throws -> String {
        i += 1  // opening quote
        var scalars = String.UnicodeScalarView()
        var raw: [UInt8] = []
        func flush() {
            scalars.append(contentsOf: String(decoding: raw, as: UTF8.self).unicodeScalars)
            raw.removeAll()
        }
        while true {
            guard let c = next() else { throw fail("unterminated string") }
            switch c {
            case UInt8(ascii: "\""):
                flush()
                return String(scalars)
            case 0x00..<0x20: throw fail("control character in string")
            case UInt8(ascii: "\\"):
                flush()
                guard let e = next() else { throw fail("bad escape") }
                let simple: [UInt8: UInt32] = [
                    UInt8(ascii: "\""): 0x22, UInt8(ascii: "\\"): 0x5C, UInt8(ascii: "/"): 0x2F,
                    UInt8(ascii: "b"): 0x08, UInt8(ascii: "f"): 0x0C, UInt8(ascii: "n"): 0x0A,
                    UInt8(ascii: "r"): 0x0D, UInt8(ascii: "t"): 0x09,
                ]
                var code: UInt32
                if let value = simple[e] {
                    code = value
                } else if e == UInt8(ascii: "u") {
                    code = try hex4()
                    if (0xD800...0xDBFF).contains(code) {
                        guard next() == UInt8(ascii: "\\"), next() == UInt8(ascii: "u") else {
                            throw fail("lone surrogate")
                        }
                        let low = try hex4()
                        guard (0xDC00...0xDFFF).contains(low) else { throw fail("lone surrogate") }
                        code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                    } else if (0xDC00...0xDFFF).contains(code) {
                        throw fail("lone surrogate")
                    }
                } else {
                    throw fail("bad escape")
                }
                scalars.append(Unicode.Scalar(code)!)
            default:
                raw.append(c)
            }
        }
    }

    /// Strict UTF-8: no overlong forms, no surrogates, nothing above U+10FFFF.
    private func validateUTF8() throws {
        var k = 0
        while k < bytes.count {
            let b0 = bytes[k]
            let (count, lower, upper): (Int, UInt8, UInt8)
            switch b0 {
            case 0x00...0x7F: k += 1; continue
            case 0xC2...0xDF: (count, lower, upper) = (1, 0x80, 0xBF)
            case 0xE0: (count, lower, upper) = (2, 0xA0, 0xBF)
            case 0xE1...0xEC, 0xEE...0xEF: (count, lower, upper) = (2, 0x80, 0xBF)
            case 0xED: (count, lower, upper) = (2, 0x80, 0x9F)
            case 0xF0: (count, lower, upper) = (3, 0x90, 0xBF)
            case 0xF1...0xF3: (count, lower, upper) = (3, 0x80, 0xBF)
            case 0xF4: (count, lower, upper) = (3, 0x80, 0x8F)
            default: throw fail("invalid UTF-8")
            }
            // Continuation bytes k+1...k+count must exist; the first has a narrowed range.
            guard k + count < bytes.count, (lower...upper).contains(bytes[k + 1]) else {
                throw fail("invalid UTF-8")
            }
            for j in 2..<(count + 1) {
                guard (0x80...0xBF).contains(bytes[k + j]) else { throw fail("invalid UTF-8") }
            }
            k += count + 1
        }
    }
}

private extension Data {
    mutating func appendLE<T: FixedWidthInteger>(_ value: T) {
        Swift.withUnsafeBytes(of: value.littleEndian) { append(contentsOf: $0) }
    }

    mutating func appendLabel(_ label: String) throws {
        try WifiContract.checkLabel(label)
        append(UInt8(label.utf8.count))
        append(Data(label.utf8))
    }
}
