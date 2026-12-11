import Foundation
import Network
import Security
import XCTest

@testable import SidecarHost

/// W0b spike (docs/WIFI-PROTOCOL.md): an in-process P-256 host identity with a hand-built
/// self-signed certificate, Network.framework TLS 1.3 on loopback, exact SPKI pinning in the
/// client's verify block, the connect challenge/HMAC proof, and prompt cancellation.
/// Host and tablet logic here is throwaway test code; W2 builds the real transport.
final class WifiTLSSpikeTests: XCTestCase {
    private typealias W = WifiContract

    private static var identity: SpikeIdentity!

    override class func setUp() {
        super.setUp()
        identity = try! SpikeIdentity()
    }

    override class func tearDown() {
        identity = nil
        super.tearDown()
    }

    func testIdentityCertificateIsPinnedBySPKI() throws {
        let identity = try XCTUnwrap(Self.identity)
        XCTAssertEqual(try W.spkiPin(certificateDER: identity.certificateDER), identity.pin)
        XCTAssertEqual(try W.certificateSPKI(identity.certificateDER).suffix(65), identity.publicPoint)
    }

    func testPinnedConnectAndProofReachSessionReady() throws {
        let peerID = Data((0..<16).map { _ in UInt8.random(in: 0...255) })
        let secret = Data((0..<32).map { _ in UInt8.random(in: 0...255) })
        let host = try SpikeHost(identity: Self.identity, peers: [peerID: secret])
        defer { host.stop() }
        let tablet = try SpikeClient.connect(port: host.port, pin: Self.identity.pin)
        defer { tablet.cancel() }
        XCTAssertEqual(tablet.negotiatedVersion, .TLSv13)
        try tablet.write(W.preface(features: W.featureHeartbeat | W.featureRecvReport))
        XCTAssertEqual(try W.parsePreface(tablet.read(8)).features, W.featureHeartbeat)
        let reply = try tablet.authenticate(peerID: peerID, secret: secret, pin: Self.identity.pin)
        XCTAssertEqual(reply, W.message("session_ready"))
        try tablet.write(SpikeHost.hello)
        XCTAssertEqual(host.waitOutcome(), "streaming:1:18")
    }

    func testWrongSecretGetsInvalidProof() throws {
        let peerID = Data(repeating: 7, count: 16)
        let host = try SpikeHost(identity: Self.identity, peers: [peerID: Data(repeating: 1, count: 32)])
        defer { host.stop() }
        let tablet = try SpikeClient.connect(port: host.port, pin: Self.identity.pin)
        defer { tablet.cancel() }
        try tablet.write(W.preface(features: 0))
        _ = try tablet.read(8)
        let reply = try tablet.authenticate(
            peerID: peerID, secret: Data(repeating: 2, count: 32), pin: Self.identity.pin)
        XCTAssertEqual(reply, W.message("error", ["code": .string("invalid_proof")]))
        XCTAssertEqual(host.waitOutcome(), "invalid_proof")
    }

    func testMismatchedPinFailsTheHandshakeBeforeAnyApplicationByte() throws {
        let host = try SpikeHost(identity: Self.identity, peers: [:])
        defer { host.stop() }
        var wrong = Self.identity.pin
        wrong[0] ^= 0xFF
        XCTAssertThrowsError(try SpikeClient.connect(port: host.port, pin: wrong))
        XCTAssertFalse(host.receivedApplicationData)
    }

    func testCancelUnblocksAPendingRead() throws {
        let host = try SpikeHost(identity: Self.identity, peers: [:])
        defer { host.stop() }
        let tablet = try SpikeClient.connect(port: host.port, pin: Self.identity.pin)
        _ = try tablet.read(8)  // host preface; the host now waits for ours
        let done = DispatchSemaphore(value: 0)
        var failed = false
        DispatchQueue.global().async {
            failed = (try? tablet.read(4)) == nil
            done.signal()
        }
        Thread.sleep(forTimeInterval: 0.2)
        let started = Date()
        tablet.cancel()
        XCTAssertEqual(done.wait(timeout: .now() + 2), .success)
        XCTAssertTrue(failed)
        XCTAssertLessThan(Date().timeIntervalSince(started), 1)
    }

    /// Swift tablet role against the Python host spike (sidecar_host/tests/wifi_interop_host.py).
    /// Opt-in because it needs python3 and openssl: OTTER_WIFI_INTEROP=1 swift test.
    func testInteropWithPythonHost() throws {
        guard ProcessInfo.processInfo.environment["OTTER_WIFI_INTEROP"] == "1" else {
            throw XCTSkip("set OTTER_WIFI_INTEROP=1 to run against the Python host")
        }
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../../../../sidecar_host").standardizedFileURL
        let peerID = Data(repeating: 0x11, count: 16)
        let secret = Data(repeating: 0x22, count: 32)
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        process.arguments = ["python3", "tests/wifi_interop_host.py", W.base64url(peerID), W.base64url(secret)]
        process.currentDirectoryURL = root
        let output = Pipe()
        process.standardOutput = output
        try process.run()
        defer { if process.isRunning { process.terminate() } }
        let lines = LineReader(output.fileHandleForReading)
        let ready = try JSONSerialization.jsonObject(with: Data(try XCTUnwrap(lines.next()).utf8)) as! [String: Any]
        let pin = try W.decodeBase64url(ready["pin"] as! String, size: 32)
        let port = UInt16(ready["port"] as! Int)

        var wrong = pin
        wrong[31] ^= 1
        XCTAssertThrowsError(try SpikeClient.connect(port: port, pin: wrong))
        XCTAssertTrue(lines.next()?.hasPrefix("outcome closed:") == true)  // host never got app data

        let tablet = try SpikeClient.connect(port: port, pin: pin)
        defer { tablet.cancel() }
        XCTAssertEqual(tablet.negotiatedVersion, .TLSv13)
        try tablet.write(W.preface(features: W.featureHeartbeat))
        XCTAssertEqual(try W.parsePreface(tablet.read(8)).features, W.featureHeartbeat)
        let reply = try tablet.authenticate(peerID: peerID, secret: secret, pin: pin)
        XCTAssertEqual(reply, W.message("session_ready"))
        try tablet.write(SpikeHost.hello)
        XCTAssertEqual(lines.next(), "outcome streaming:1:18:1")
    }
}

// MARK: - Identity

/// P-256 key plus a self-signed X.509 v3 certificate built by hand (no dependencies), held in a
/// throwaway file keychain because macOS only forms a SecIdentity from keychain items.
final class SpikeIdentity {
    let secIdentity: SecIdentity
    let certificateDER: Data
    let publicPoint: Data
    let pin: Data
    private let keychain: SecKeychain
    private let keychainPath: String

    init() throws {
        keychainPath = NSTemporaryDirectory() + "otter-wifi-spike-\(UUID().uuidString).keychain"
        var keychain: SecKeychain?
        let password = UUID().uuidString
        try Self.check(SecKeychainCreate(keychainPath, UInt32(password.utf8.count), password, false, nil, &keychain))
        self.keychain = keychain!
        var error: Unmanaged<CFError>?
        let attributes: [CFString: Any] = [
            kSecAttrKeyType: kSecAttrKeyTypeECSECPrimeRandom,
            kSecAttrKeySizeInBits: 256,
            kSecUseKeychain: keychain!,
            kSecPrivateKeyAttrs: [kSecAttrIsPermanent: true, kSecAttrLabel: "Otter Wi-Fi spike"],
        ]
        guard let key = SecKeyCreateRandomKey(attributes as CFDictionary, &error),
              let publicKey = SecKeyCopyPublicKey(key),
              let point = SecKeyCopyExternalRepresentation(publicKey, &error) as Data?
        else { throw error!.takeRetainedValue() }
        publicPoint = point
        certificateDER = try Self.selfSignedCertificate(key: key, publicPoint: point)
        pin = try WifiContract.spkiPin(certificateDER: certificateDER)
        guard let certificate = SecCertificateCreateWithData(nil, certificateDER as CFData) else {
            throw WifiContract.Failure("certificate rejected by Security.framework")
        }
        let add: [CFString: Any] = [kSecValueRef: certificate, kSecUseKeychain: keychain!]
        try Self.check(SecItemAdd(add as CFDictionary, nil))
        var identity: SecIdentity?
        try Self.check(SecIdentityCreateWithCertificate(keychain, certificate, &identity))
        secIdentity = identity!
    }

    deinit {
        SecKeychainDelete(keychain)
        try? FileManager.default.removeItem(atPath: keychainPath)
    }

    private static func check(_ status: OSStatus) throws {
        guard status == errSecSuccess else {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(status))
        }
    }

    static func der(_ tag: UInt8, _ content: Data) -> Data {
        var out = Data([tag])
        if content.count < 0x80 {
            out.append(UInt8(content.count))
        } else {
            let length = withUnsafeBytes(of: UInt32(content.count).bigEndian, Array.init).drop { $0 == 0 }
            out.append(0x80 | UInt8(length.count))
            out.append(contentsOf: length)
        }
        return out + content
    }

    static func selfSignedCertificate(key: SecKey, publicPoint: Data) throws -> Data {
        let ecdsaSHA256 = Data([0x06, 0x08, 0x2A, 0x86, 0x48, 0xCE, 0x3D, 0x04, 0x03, 0x02])
        let ecPublicKey = Data([0x06, 0x07, 0x2A, 0x86, 0x48, 0xCE, 0x3D, 0x02, 0x01])
        let prime256v1 = Data([0x06, 0x08, 0x2A, 0x86, 0x48, 0xCE, 0x3D, 0x03, 0x01, 0x07])
        let commonName = Data([0x06, 0x03, 0x55, 0x04, 0x03])
        let name = der(0x30, der(0x31, der(0x30, commonName + der(0x0C, Data("Otter Host".utf8)))))
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(identifier: "UTC")
        formatter.dateFormat = "yyMMddHHmmss'Z'"
        let now = Date()
        // Validity is informational: clients trust the SPKI pin, never the dates.
        let validity = der(0x30, der(0x17, Data(formatter.string(from: now.addingTimeInterval(-86_400)).utf8))
            + der(0x17, Data(formatter.string(from: now.addingTimeInterval(10 * 365 * 86_400)).utf8)))
        var serial = Data((0..<16).map { _ in UInt8.random(in: 0...255) })
        serial[0] &= 0x7F
        serial[0] |= 0x01
        let spki = der(0x30, der(0x30, ecPublicKey + prime256v1) + der(0x03, Data([0]) + publicPoint))
        let tbs = der(0x30, der(0xA0, der(0x02, Data([2]))) + der(0x02, serial) + der(0x30, ecdsaSHA256)
            + name + validity + name + spki)
        var error: Unmanaged<CFError>?
        guard let signature = SecKeyCreateSignature(
            key, .ecdsaSignatureMessageX962SHA256, tbs as CFData, &error) as Data?
        else { throw error!.takeRetainedValue() }
        return der(0x30, tbs + der(0x30, ecdsaSHA256) + der(0x03, Data([0]) + signature))
    }
}

// MARK: - Blocking NWConnection wrapper

final class SpikeClient {
    enum Failure: Error { case closed, timeout }

    let connection: NWConnection
    private(set) var negotiatedVersion: tls_protocol_version_t?
    private let queue = DispatchQueue(label: "otter.wifi.spike.client")

    init(_ connection: NWConnection) { self.connection = connection }

    /// The tablet role: TLS 1.3 only, and the verify block accepts exactly one SPKI pin.
    static func connect(port: UInt16, pin: Data) throws -> SpikeClient {
        let tls = NWProtocolTLS.Options()
        let options = tls.securityProtocolOptions
        sec_protocol_options_set_min_tls_protocol_version(options, .TLSv13)
        sec_protocol_options_set_max_tls_protocol_version(options, .TLSv13)
        let verifyQueue = DispatchQueue(label: "otter.wifi.spike.verify")
        sec_protocol_options_set_verify_block(options, { _, trust, complete in
            let trust = sec_trust_copy_ref(trust).takeRetainedValue()
            guard let chain = SecTrustCopyCertificateChain(trust) as? [SecCertificate],
                  let leaf = chain.first,
                  let leafPin = try? WifiContract.spkiPin(certificateDER: SecCertificateCopyData(leaf) as Data)
            else { return complete(false) }
            complete(leafPin == pin)  // exact pin; chain, name and dates are deliberately not used
        }, verifyQueue)
        let parameters = NWParameters(tls: tls, tcp: NWProtocolTCP.Options())
        let connection = NWConnection(host: "127.0.0.1", port: NWEndpoint.Port(rawValue: port)!, using: parameters)
        let client = SpikeClient(connection)
        try client.start()
        return client
    }

    func start() throws {
        let ready = DispatchSemaphore(value: 0)
        var result: Result<Void, Error> = .failure(Failure.timeout)
        connection.stateUpdateHandler = { [weak self] state in
            switch state {
            case .ready:
                if let metadata = self?.connection.metadata(definition: NWProtocolTLS.definition)
                    as? NWProtocolTLS.Metadata {
                    self?.negotiatedVersion = sec_protocol_metadata_get_negotiated_tls_protocol_version(
                        metadata.securityProtocolMetadata)
                }
                result = .success(())
                ready.signal()
            case .failed(let error), .waiting(let error):
                result = .failure(error)
                ready.signal()
            case .cancelled:
                result = .failure(Failure.closed)
                ready.signal()
            default: break
            }
        }
        connection.start(queue: queue)
        _ = ready.wait(timeout: .now() + 5)
        connection.stateUpdateHandler = nil
        if case .failure = result { connection.cancel() }
        try result.get()
    }

    func cancel() { connection.cancel() }

    func write(_ data: Data) throws {
        let done = DispatchSemaphore(value: 0)
        var failure: Error?
        connection.send(content: data, completion: .contentProcessed { error in
            failure = error
            done.signal()
        })
        guard done.wait(timeout: .now() + 5) == .success else { throw Failure.timeout }
        if let failure { throw failure }
    }

    func read(_ count: Int) throws -> Data {
        let done = DispatchSemaphore(value: 0)
        var result: Result<Data, Error> = .failure(Failure.closed)
        connection.receive(minimumIncompleteLength: count, maximumLength: count) { data, _, _, error in
            if let error {
                result = .failure(error)
            } else if let data, data.count == count {
                result = .success(data)
            }
            done.signal()
        }
        guard done.wait(timeout: .now() + 5) == .success else { throw Failure.timeout }
        return try result.get()
    }

    func send(_ message: WifiContract.Object) throws { try write(WifiContract.encodeMessage(message)) }

    func receive() throws -> WifiContract.Object {
        let header = try read(4)
        let length = header.reversed().reduce(UInt32(0)) { $0 << 8 | UInt32($1) }
        return try WifiContract.parseMessage(read(WifiContract.checkFrameLength(length)))
    }

    /// connect_request → challenge → proof; returns the host's final reply.
    func authenticate(peerID: Data, secret: Data, pin: Data) throws -> WifiContract.Object {
        typealias W = WifiContract
        try send(W.message("connect_request", ["peer_id": .string(W.base64url(peerID))]))
        let challenge = try receive()
        guard challenge["type"] == .string("challenge"),
              case .string(let session)? = challenge["session_id"], case .string(let nonce)? = challenge["nonce"]
        else { return challenge }
        let mac = try W.proofMAC(secret: secret, pin: pin, peerID: peerID,
                                 sessionID: W.decodeBase64url(session), nonce: W.decodeBase64url(nonce))
        try send(W.message("proof", ["mac": .string(W.base64url(mac))]))
        return try receive()
    }
}

// MARK: - Host spike

final class SpikeHost {
    typealias W = WifiContract
    static let hello: Data = {
        var d = Data([19, 0, 0, 0, 0x01, 1, 0])
        for value: UInt32 in [1920, 1200, 320] { d.append(contentsOf: withUnsafeBytes(of: value.littleEndian, Array.init)) }
        d.append(contentsOf: [30, 0, 18, 0])
        return d
    }()

    private(set) var port: UInt16 = 0
    private let listener: NWListener
    private let peers: [Data: Data]
    private let pin: Data
    private let lock = NSLock()
    private var outcomes: [String] = []
    private var applicationData = false
    private let outcome = DispatchSemaphore(value: 0)

    var receivedApplicationData: Bool { lock.withLock { applicationData } }

    init(identity: SpikeIdentity, peers: [Data: Data]) throws {
        self.peers = peers
        pin = identity.pin
        let tls = NWProtocolTLS.Options()
        let options = tls.securityProtocolOptions
        sec_protocol_options_set_local_identity(options, sec_identity_create(identity.secIdentity)!)
        sec_protocol_options_set_min_tls_protocol_version(options, .TLSv13)
        sec_protocol_options_set_max_tls_protocol_version(options, .TLSv13)
        let parameters = NWParameters(tls: tls, tcp: NWProtocolTCP.Options())
        parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        listener = try NWListener(using: parameters)
        let ready = DispatchSemaphore(value: 0)
        listener.stateUpdateHandler = { state in
            if case .ready = state { ready.signal() }
        }
        listener.newConnectionHandler = { [weak self] connection in
            DispatchQueue.global().async { self?.serve(connection) }
        }
        listener.start(queue: DispatchQueue(label: "otter.wifi.spike.listener"))
        guard ready.wait(timeout: .now() + 5) == .success, let port = listener.port?.rawValue else {
            throw SpikeClient.Failure.timeout
        }
        self.port = port
    }

    func stop() { listener.cancel() }

    func waitOutcome() -> String? {
        guard outcome.wait(timeout: .now() + 5) == .success else { return nil }
        return lock.withLock { outcomes.removeFirst() }
    }

    private func finish(_ result: String) {
        lock.withLock { outcomes.append(result) }
        outcome.signal()
    }

    private func serve(_ connection: NWConnection) {
        let peer = SpikeClient(connection)
        do {
            try peer.start()
            try peer.write(W.preface(features: W.featureHeartbeat))
            _ = try W.parsePreface(peer.read(8))
            let request = try peer.receive()
            lock.withLock { applicationData = true }
            guard request["type"] == .string("connect_request"), case .string(let id)? = request["peer_id"] else {
                try peer.send(W.message("error", ["code": .string("protocol_error")]))
                return finish("protocol_error")
            }
            let peerID = try W.decodeBase64url(id)
            guard let secret = peers[peerID] else {
                try peer.send(W.message("error", ["code": .string("revoked")]))
                return finish("revoked")
            }
            let session = Data((0..<16).map { _ in UInt8.random(in: 0...255) })
            let nonce = Data((0..<32).map { _ in UInt8.random(in: 0...255) })
            try peer.send(W.message("challenge", [
                "session_id": .string(W.base64url(session)), "nonce": .string(W.base64url(nonce)),
            ]))
            let proof = try peer.receive()
            guard case .string(let mac)? = proof["mac"],
                  try W.verifyProof(secret: secret, pin: pin, peerID: peerID, sessionID: session,
                                    nonce: nonce, mac: W.decodeBase64url(mac))
            else {
                try peer.send(W.message("error", ["code": .string("invalid_proof")]))
                return finish("invalid_proof")
            }
            try peer.send(W.message("session_ready"))
            let header = try peer.read(5)
            let body = try peer.read(Int(header[0]) - 1)
            finish("streaming:\(header[4]):\(body.count)")
        } catch {
            finish("closed")
        }
        connection.cancel()
    }
}

/// Reads newline-terminated lines from a pipe with a timeout per line.
final class LineReader {
    private let handle: FileHandle
    private var buffer = Data()

    init(_ handle: FileHandle) { self.handle = handle }

    func next(timeout: TimeInterval = 10) -> String? {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if let newline = buffer.firstIndex(of: 0x0A) {
                let line = String(decoding: buffer[..<newline], as: UTF8.self)
                buffer.removeSubrange(...newline)
                return line
            }
            let chunk = handle.availableData
            if chunk.isEmpty { return nil }
            buffer.append(chunk)
        }
        return nil
    }
}
