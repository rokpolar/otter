import Foundation
import XCTest

@testable import SidecarHost

/// Host half of the Kotlin/JVM ↔ Swift end-to-end check (android WifiMacInteropTest). Opt-in:
/// OTTER_WIFI_SERVE=1 serves the real `WifiListener` on loopback, prints the invitation, approves
/// the pairing request, then takes the reconnected tablet through `WifiTransport` and `readHello`
/// exactly as `StreamSession` does, and prints what arrived. It also runs the real OTDC
/// `DiscoveryResponder` on a loopback port for the Kotlin `OtdcProber` (unicast, no group).
final class WifiJvmInteropTests: XCTestCase {
    private func emit(_ line: String) {
        FileHandle.standardOutput.write(Data((line + "\n").utf8))
    }

    func testServeForJvmTablet() throws {
        guard ProcessInfo.processInfo.environment["OTTER_WIFI_SERVE"] == "1" else {
            throw XCTSkip("set OTTER_WIFI_SERVE=1 to serve a JVM tablet")
        }
        let files = temporaryPrivateFiles()
        defer { try? FileManager.default.removeItem(at: files.directory) }
        let identity = try HostIdentityStore(files: files).loadOrCreate()
        let name = "otter-wifi-interop-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defer { defaults.removePersistentDomain(forName: name) }
        let peers = PeerStore(secrets: InMemorySecretStore(), defaults: defaults)
        let book = InvitationBook { try peers.commit(peerID: $0, secret: $1, label: $2) }
        var configuration = WifiListener.Configuration()
        configuration.preferredPort = 0
        configuration.loopbackOnly = true
        let listener = WifiListener(
            identity: identity, peers: peers, invitations: book, configuration: configuration,
            policy: { LocalNetworkPolicy(interfaces: []) })
        listener.log = { [self] in emit("log \($0)") }
        let port = try listener.start()
        defer { listener.stop() }
        var discovery = DiscoveryResponder.Configuration()
        discovery.port = 0
        discovery.joinGroup = false
        discovery.announceDelays = []
        let responder = DiscoveryResponder(
            advert: .init(tcpPort: port, hostHint: identity.pin.prefix(8), label: "Swift Host", pairingOpen: true),
            configuration: discovery, policy: { LocalNetworkPolicy(interfaces: []) })
        let udpPort = try responder.start()
        defer { responder.stop() }
        emit("otdc \(udpPort) tcp \(port)")
        let text = try book.create(
            pin: identity.pin, endpoints: [try WifiContract.parseEndpoint("127.0.0.1:\(port)")], label: "Swift Host")
        let code = try XCTUnwrap(book.current()?.code)
        emit(#"{"invitation":"\#(text)","pin_code":"\#(code)"}"#)

        if ProcessInfo.processInfo.environment["OTTER_WIFI_LOCKOUT"] == "1" {
            // Keep serving until the client has checked the spent QR and PIN too.
            _ = readLine()
            XCTAssertNil(book.current())
            XCTAssertTrue(peers.tablets.isEmpty)
            return
        }
        let deadline = Date().addingTimeInterval(30)
        while book.current()?.pending == nil {
            guard Date() < deadline else { return XCTFail("no pairing request") }
            Thread.sleep(forTimeInterval: 0.05)
        }
        emit("event pending \(book.current()?.pending?.label ?? "")")
        book.decide(approve: true)

        let transport = WifiTransport(listener: listener)
        defer { transport.close() }
        let stream = try transport.connect(timeout: 30)
        let hello = try readHello(from: stream, timeout: TransportMode.wifi.helloTimeout, isStopped: { false })
        let features = try XCTUnwrap((stream as? NetworkByteStream)?.features)
        XCTAssertEqual(features, WifiContract.knownFeatures)
        let writer = WifiWriter(output: stream, gate: FrameTransmissionGate(), features: features)
        let ping = WifiContract.serialize(WifiContract.Ping(seq: 42, timeMicros: 1234))
        writer.control(.ping, ping)
        let limit = ProcessInfo.processInfo.systemUptime + 5
        let pong = try readPacket(from: stream, deadline: limit)
        XCTAssertEqual(pong.0, .pong)
        XCTAssertEqual(pong.1, ping)
        let report = try readPacket(from: stream, deadline: limit)
        XCTAssertEqual(report.0, .recvReport)
        XCTAssertEqual(WifiContract.parseRecvReport(report.1)?.framesDecoded, 7)
        emit(
            "outcome hello \(hello.width)x\(hello.height) fps \(hello.fps) bitrate \(hello.bitrateMbps)"
                + " tablet \(transport.peerLabel ?? "?") trusted \(peers.tablets.count)")
    }
}
