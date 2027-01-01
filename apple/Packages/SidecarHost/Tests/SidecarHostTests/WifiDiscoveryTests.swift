import CoreImage
import Darwin
import Foundation
import XCTest

@testable import SidecarHost

private func bytes(_ count: Int, _ value: UInt8) -> Data { Data(repeating: value, count: count) }

private func freshDefaults() -> UserDefaults {
    let name = "otter-wifi-w3-tests-\(UUID().uuidString)"
    let defaults = UserDefaults(suiteName: name)!
    defaults.removePersistentDomain(forName: name)
    return defaults
}

/// A UDP socket on 127.0.0.1 that plays the tablet's prober.
private final class ProbeSocket {
    let fd: Int32

    init() {
        fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP)
        var address = sockaddr_in()
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        address.sin_family = sa_family_t(AF_INET)
        address.sin_addr.s_addr = inet_addr("127.0.0.1")
        _ = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
    }

    deinit { close(fd) }

    func send(_ data: Data, port: UInt16) {
        var address = sockaddr_in()
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        address.sin_family = sa_family_t(AF_INET)
        address.sin_port = port.bigEndian
        address.sin_addr.s_addr = inet_addr("127.0.0.1")
        _ = data.withUnsafeBytes { raw in
            withUnsafePointer(to: &address) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                    sendto(fd, raw.baseAddress, raw.count, 0, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
                }
            }
        }
    }

    /// Every datagram that arrives within `seconds`.
    func receive(for seconds: TimeInterval) -> [Data] {
        var result: [Data] = []
        let deadline = Date().addingTimeInterval(seconds)
        var buffer = [UInt8](repeating: 0, count: 1024)
        while Date() < deadline {
            var descriptor = pollfd(fd: fd, events: Int16(POLLIN), revents: 0)
            let wait = Int32(max(1, deadline.timeIntervalSinceNow * 1000))
            guard poll(&descriptor, 1, wait) > 0 else { continue }
            let count = recv(fd, &buffer, buffer.count, 0)
            if count > 0 { result.append(Data(buffer[0..<count])) }
        }
        return result
    }
}

/// OTDC (docs/WIFI-PROTOCOL.md): unicast REPLY to PROBE from an allowed peer, echoing the
/// request ID; everything else is silently ignored; replies are rate-limited per address.
final class DiscoveryResponderTests: XCTestCase {
    typealias W = WifiContract

    private let advert = DiscoveryResponder.Advert(
        tcpPort: 27184, hostHint: Data((1...8).map { UInt8($0) }), label: "Studio Mac", pairingOpen: false)

    private func makeResponder(
        accepts: ((String) -> Bool)? = nil, repliesPerWindow: Int = 4
    ) throws -> (DiscoveryResponder, UInt16) {
        var configuration = DiscoveryResponder.Configuration()
        configuration.port = 0
        configuration.joinGroup = false
        configuration.repliesPerWindow = repliesPerWindow
        configuration.announceDelays = []
        let responder = DiscoveryResponder(
            advert: advert, configuration: configuration, policy: { LocalNetworkPolicy(interfaces: []) },
            accepts: accepts)
        responder.log = { _ in }
        let port = try responder.start()
        addTeardownBlock { responder.stop() }
        return (responder, port)
    }

    private func probe(_ id: UInt8) -> Data {
        W.Discovery(kind: .probe, requestID: bytes(8, id)).serialized
    }

    func testProbeGetsAUnicastReplyWithTheRequestID() throws {
        let (_, port) = try makeResponder()
        let tablet = ProbeSocket()
        tablet.send(probe(7), port: port)
        let replies = tablet.receive(for: 0.5).compactMap(W.Discovery.init(datagram:))
        XCTAssertEqual(replies.count, 1)
        let reply = try XCTUnwrap(replies.first)
        XCTAssertEqual(reply.kind, .reply)
        XCTAssertEqual(reply.requestID, bytes(8, 7))
        XCTAssertEqual(reply.tcpPort, 27184)
        XCTAssertEqual(reply.hostHint, advert.hostHint)
        XCTAssertEqual(reply.label, "Studio Mac")
        XCTAssertFalse(reply.pairingOpen)
    }

    func testReplyCarriesTheOpenInvitationFlag() throws {
        let (responder, port) = try makeResponder()
        var open = advert
        open.pairingOpen = true
        responder.update(open)
        let tablet = ProbeSocket()
        tablet.send(probe(1), port: port)
        let reply = try XCTUnwrap(tablet.receive(for: 0.5).compactMap(W.Discovery.init(datagram:)).first)
        XCTAssertTrue(reply.pairingOpen)
    }

    func testNonProbesAndMalformedDatagramsAreIgnored() throws {
        let (_, port) = try makeResponder()
        let tablet = ProbeSocket()
        let announce = W.Discovery(
            kind: .announce, requestID: Data(count: 8), tcpPort: 1, hostHint: bytes(8, 1), label: "x")
        tablet.send(announce.serialized, port: port)
        tablet.send(Data("OTDC".utf8), port: port)
        var wrongVersion = probe(2)
        wrongVersion[4] = 9
        tablet.send(wrongVersion, port: port)
        tablet.send(Data(repeating: 0, count: 600), port: port)
        XCTAssertEqual(tablet.receive(for: 0.5), [])
    }

    func testPeersTheListenerWouldRefuseGetNoReply() throws {
        var asked: [String] = []
        let (_, port) = try makeResponder(accepts: { asked.append($0); return false })
        let tablet = ProbeSocket()
        tablet.send(probe(3), port: port)
        XCTAssertEqual(tablet.receive(for: 0.4), [])
        XCTAssertEqual(asked, ["127.0.0.1"])
    }

    func testRepliesAreRateLimitedPerAddress() throws {
        let (_, port) = try makeResponder(repliesPerWindow: 3)
        let tablet = ProbeSocket()
        for id in 0..<8 { tablet.send(probe(UInt8(id)), port: port) }
        XCTAssertEqual(tablet.receive(for: 0.6).count, 3)
    }

    func testStopReleasesThePort() throws {
        let (responder, port) = try makeResponder()
        responder.stop()
        let tablet = ProbeSocket()
        tablet.send(probe(4), port: port)
        XCTAssertEqual(tablet.receive(for: 0.3), [])
    }
}

/// Host side of USB-assisted pairing: nothing without an offer, commit only on a matching
/// "stored" within 30 s, and the result lands in the same peer store QR pairing uses.
final class USBProvisionerTests: XCTestCase {
    typealias W = WifiContract

    private var now = Date(timeIntervalSince1970: 1_000_000)
    private var sent: [Data] = []
    private var committed: [(Data, Data, String)] = []
    private var failCommit = false
    private var counter: UInt8 = 0

    private func makeProvisioner() -> USBProvisioner {
        USBProvisioner(
            commit: { [unowned self] peer, secret, label in
                if self.failCommit { throw NSError(domain: "test", code: 1) }
                self.committed.append((peer, secret, label))
            },
            send: { [unowned self] in self.sent.append($0) },
            now: { [unowned self] in self.now },
            random: { [unowned self] count in
                self.counter += 1
                return bytes(count, self.counter)
            })
    }

    private let endpoints = [try! W.parseEndpoint("192.168.1.10:27184")]
    private func offer(_ label: String = "Galaxy Tab") -> Data { try! W.serializeWifiOffer(label: label) }

    private func result(_ peerID: Data, _ status: W.ProvisionResult.Status) -> Data {
        W.serialize(W.ProvisionResult(peerID: peerID, status: status))
    }

    func testNoOfferMeansNothingIsSent() {
        let provisioner = makeProvisioner()
        XCTAssertFalse(provisioner.provision(pin: bytes(32, 9), hostLabel: "Mac", endpoints: endpoints))
        XCTAssertTrue(sent.isEmpty)
        XCTAssertFalse(provisioner.receiveOffer(Data([1, 0])), "malformed offer")
        XCTAssertFalse(provisioner.receiveOffer(Data([2, 0, 1, 0x41])), "unknown version")
        XCTAssertNil(provisioner.tabletLabel)
    }

    func testStoredResultCommitsTheSameCredential() throws {
        let provisioner = makeProvisioner()
        XCTAssertTrue(provisioner.receiveOffer(offer()))
        XCTAssertFalse(provisioner.receiveOffer(offer("Other")), "one offer per session")
        XCTAssertTrue(provisioner.provision(pin: bytes(32, 9), hostLabel: "Studio Mac", endpoints: endpoints))
        XCTAssertFalse(
            provisioner.provision(pin: bytes(32, 9), hostLabel: "Studio Mac", endpoints: endpoints),
            "one provision in flight")
        let packet = try XCTUnwrap(W.parseWifiProvision(try XCTUnwrap(sent.first)))
        XCTAssertEqual(packet.pin, bytes(32, 9))
        XCTAssertEqual(packet.label, "Studio Mac")
        XCTAssertEqual(packet.endpoints, endpoints)
        XCTAssertTrue(committed.isEmpty, "nothing is trusted before the tablet answers")

        XCTAssertNil(provisioner.receiveResult(result(bytes(16, 77), .stored)), "another peer ID")
        XCTAssertNil(provisioner.receiveResult(Data([1])), "malformed")
        XCTAssertEqual(provisioner.receiveResult(result(packet.peerID, .stored)), .stored(label: "Galaxy Tab"))
        XCTAssertEqual(committed.count, 1)
        XCTAssertEqual(committed.first?.0, packet.peerID)
        XCTAssertEqual(committed.first?.1, packet.secret)
        XCTAssertEqual(committed.first?.2, "Galaxy Tab")
        XCTAssertNil(provisioner.receiveResult(result(packet.peerID, .stored)), "a repeat is ignored")
        XCTAssertEqual(committed.count, 1)
    }

    func testLateDeclinedAndFailedResultsCommitNothing() throws {
        let provisioner = makeProvisioner()
        provisioner.receiveOffer(offer())
        provisioner.provision(pin: bytes(32, 9), hostLabel: "Mac", endpoints: endpoints)
        let first = try XCTUnwrap(W.parseWifiProvision(sent[0]))
        now += 30
        XCTAssertNil(provisioner.receiveResult(result(first.peerID, .stored)))
        XCTAssertEqual(provisioner.outcome, .timedOut)

        provisioner.provision(pin: bytes(32, 9), hostLabel: "Mac", endpoints: endpoints)
        let second = try XCTUnwrap(W.parseWifiProvision(sent[1]))
        XCTAssertNotEqual(first.peerID, second.peerID, "each attempt is a fresh credential")
        XCTAssertEqual(provisioner.receiveResult(result(second.peerID, .declined)), .declined)

        provisioner.provision(pin: bytes(32, 9), hostLabel: "Mac", endpoints: endpoints)
        let third = try XCTUnwrap(W.parseWifiProvision(sent[2]))
        XCTAssertEqual(provisioner.receiveResult(result(third.peerID, .storageUnavailable)), .storageUnavailable)

        failCommit = true
        provisioner.provision(pin: bytes(32, 9), hostLabel: "Mac", endpoints: endpoints)
        let fourth = try XCTUnwrap(W.parseWifiProvision(sent[3]))
        XCTAssertEqual(provisioner.receiveResult(result(fourth.peerID, .stored)), .hostStoreFailed)
        XCTAssertTrue(committed.isEmpty)
    }

    /// The USB-provisioned tablet is an ordinary peer: trusted, listed, revocable.
    func testProvisionedTabletIsRevokedLikeAQRPairedOne() throws {
        let peers = PeerStore(secrets: InMemorySecretStore(), defaults: freshDefaults())
        var sentBody = Data()
        let provisioner = USBProvisioner(
            commit: { try peers.commit(peerID: $0, secret: $1, label: $2) }, send: { sentBody = $0 })
        provisioner.receiveOffer(offer())
        provisioner.provision(pin: bytes(32, 9), hostLabel: "Mac", endpoints: endpoints)
        let packet = try XCTUnwrap(W.parseWifiProvision(sentBody))
        provisioner.receiveResult(result(packet.peerID, .stored))
        XCTAssertTrue(peers.isTrusted(packet.peerID))
        XCTAssertEqual(peers.secret(for: packet.peerID), packet.secret)
        XCTAssertEqual(peers.tablets.map(\.label), ["Galaxy Tab"])
        var revoked: [Data] = []
        peers.onRevoke = { revoked.append($0) }
        peers.revoke(packet.peerID)
        XCTAssertFalse(peers.isTrusted(packet.peerID))
        XCTAssertEqual(revoked, [packet.peerID])
    }

    func testStoredResultOverTheTabletLimitIsReportedAsFull() throws {
        let peers = PeerStore(secrets: InMemorySecretStore(), defaults: freshDefaults())
        for id in 0..<PeerStore.maxTablets {
            try peers.commit(peerID: bytes(16, UInt8(id)), secret: bytes(32, 1), label: "Tab")
        }
        var sentBody = Data()
        let provisioner = USBProvisioner(
            commit: { try peers.commit(peerID: $0, secret: $1, label: $2) }, send: { sentBody = $0 })
        provisioner.receiveOffer(offer())
        provisioner.provision(pin: bytes(32, 9), hostLabel: "Mac", endpoints: endpoints)
        let packet = try XCTUnwrap(W.parseWifiProvision(sentBody))
        XCTAssertEqual(provisioner.receiveResult(result(packet.peerID, .stored)), .hostStoreFull)
        XCTAssertFalse(peers.isPaired(packet.peerID))
    }

    /// Older peers: the packets are unknown types that the reader skips, and the CAPS bit is the
    /// documented one.
    func testLegacyReadersSkipThePacketsAndTheCapsBitIsFive() throws {
        XCTAssertEqual(CapsMessage.Flags.wifiPairing.rawValue, 0x20)
        XCTAssertEqual(PacketType.wifiOffer.rawValue, W.ControlType.wifiOffer.rawValue)
        XCTAssertEqual(PacketType.wifiProvision.rawValue, W.ControlType.wifiProvision.rawValue)
        XCTAssertEqual(PacketType.wifiProvisionResult.rawValue, W.ControlType.wifiProvisionResult.rawValue)
        // A future control type in the reserved range is skipped, and the next packet is read.
        var wire = Data()
        for payload in [Data([0x18, 1, 2, 3]), Data([PacketType.touch.rawValue, 9])] {
            wire.appendUInt32LE(UInt32(payload.count))
            wire.append(payload)
        }
        let input = InputStream(data: wire)
        input.open()
        defer { input.close() }
        let (type, body) = try readPacket(from: input)
        XCTAssertEqual(type, .touch)
        XCTAssertEqual(body, Data([9]))
    }
}

/// `WifiService` with a loopback listener and discovery responder: what it advertises and the
/// problem it shows when an approved tablet doesn't fit.
final class WifiServicePairingTests: XCTestCase {
    private typealias W = WifiContract
    private let files = temporaryPrivateFiles()
    private let prober = ProbeSocket()
    private var service: WifiService!
    private var discoveryPort: UInt16 = 0
    private var probes: UInt8 = 0

    override func tearDown() {
        service?.setSharing(false)
        service = nil
        try? FileManager.default.removeItem(at: files.directory)
        super.tearDown()
    }

    private func spin(_ what: String, until done: () -> Bool) {
        let deadline = Date().addingTimeInterval(5)
        while !done(), Date() < deadline { RunLoop.main.run(until: Date().addingTimeInterval(0.01)) }
        XCTAssertTrue(done(), what)
    }

    private func startSharing(savedTablets: Int = 0) throws {
        let secrets = InMemorySecretStore()
        let defaults = freshDefaults()
        let peers = PeerStore(secrets: secrets, defaults: defaults)
        for id in 0..<savedTablets {
            try peers.commit(peerID: bytes(16, UInt8(id)), secret: bytes(32, 1), label: "Tab \(id)")
        }
        discoveryPort = try Self.freePort()
        service = WifiService(
            identityStore: HostIdentityStore(files: files), secrets: secrets, defaults: defaults,
            listenerConfiguration: .init(preferredPort: 0, loopbackOnly: true),
            discoveryConfiguration: .init(
                port: discoveryPort, joinGroup: false, announceDelays: [], repliesPerWindow: .max))
        service.setSharing(true)
        spin("sharing started") { service.port != 0 }
    }

    /// A UDP port that was free a moment ago.
    private static func freePort() throws -> UInt16 {
        let responder = DiscoveryResponder(
            advert: .init(tcpPort: 1, hostHint: Data(count: 8), label: "test", pairingOpen: false),
            configuration: .init(port: 0, joinGroup: false, announceDelays: []))
        defer { responder.stop() }
        return try responder.start()
    }

    /// The pairing flag a tablet sees now.
    private func advertisesPairing() throws -> Bool {
        probes += 1
        prober.send(W.Discovery(kind: .probe, requestID: bytes(8, probes)).serialized, port: discoveryPort)
        let reply = prober.receive(for: 0.2).compactMap(W.Discovery.init(datagram:)).first
        return try XCTUnwrap(reply, "discovery reply").pairingOpen
    }

    private func openInvitation() throws -> W.Invitation {
        let text = try service.invitations.create(
            pin: bytes(32, 9), endpoints: [try W.parseEndpoint("192.168.1.10:27184")], label: "Mac")
        spin("invitation shown") { service.invitation?.text == text }
        return try W.parseInvitation(text, now: UInt64(Date().timeIntervalSince1970))
    }

    private func request(_ invitation: W.Invitation, peer: UInt8) throws {
        try service.invitations.reserve(
            invitationID: invitation.id, token: invitation.token, peerID: bytes(16, peer),
            secret: bytes(32, 2), label: "New tablet")
        spin("prompt shown") { service.invitation?.pending != nil }
    }

    func testPairingIsNotAdvertisedWhileATabletWaitsForApproval() throws {
        try startSharing()
        XCTAssertFalse(try advertisesPairing(), "no invitation")
        for (peer, approve) in [(UInt8(1), false), (2, true)] {
            let invitation = try openInvitation()
            XCTAssertTrue(try advertisesPairing(), "open invitation")
            try request(invitation, peer: peer)
            XCTAssertFalse(try advertisesPairing(), "waiting for approval")
            service.refreshDiscovery()  // a network change meanwhile must not bring it back
            XCTAssertFalse(try advertisesPairing(), "waiting after a network change")
            service.decide(approve: approve)
            spin("answered") { service.invitation == nil }
            XCTAssertFalse(try advertisesPairing(), "the answer used the invitation up")
        }
        _ = try openInvitation()
        XCTAssertTrue(try advertisesPairing(), "a new invitation is advertised again")
    }

    func testReplacingAWaitingInvitationAdvertisesPairingAgain() throws {
        try startSharing()
        try request(openInvitation(), peer: 1)
        XCTAssertFalse(try advertisesPairing())
        _ = try openInvitation()
        XCTAssertTrue(try advertisesPairing())
    }

    /// The tablet on the cable was refused for lack of room; removing one offers it again.
    func testRemovingATabletClearsTheLimitOnTheCableTabletToo() throws {
        try XCTSkipIf(
            LocalNetworkPolicy.current().endpoints(port: 1).isEmpty, "USB pairing needs a local network address")
        try startSharing(savedTablets: PeerStore.maxTablets)
        var sent: [Data] = []
        service.usbOffered(body: try W.serializeWifiOffer(label: "Cable tablet")) { _, body in sent.append(body) }
        func provision() throws {
            service.requestUSBProvision()
            XCTAssertEqual(service.usbPairing?.phase, .sending)
            let packet = try XCTUnwrap(sent.last.flatMap(W.parseWifiProvision))
            service.usbResult(W.serialize(W.ProvisionResult(peerID: packet.peerID, status: .stored)))
        }
        try provision()
        XCTAssertEqual(service.usbPairing?.phase, .failed(WifiService.tabletLimitProblem))
        service.refresh()
        XCTAssertEqual(service.usbPairing?.phase, .failed(WifiService.tabletLimitProblem), "still full")

        service.revoke(try XCTUnwrap(service.tablets.first))
        XCTAssertEqual(service.usbPairing?.phase, .offered)
        try provision()
        XCTAssertEqual(service.usbPairing?.phase, .stored)
        XCTAssertEqual(service.tablets.last?.label, "Cable tablet")
    }

    /// Other failures have nothing to do with room, so removing a tablet leaves them.
    func testRemovingATabletKeepsOtherCableProblems() throws {
        try XCTSkipIf(
            LocalNetworkPolicy.current().endpoints(port: 1).isEmpty, "USB pairing needs a local network address")
        try startSharing(savedTablets: 2)
        var sent = Data()
        service.usbOffered(body: try W.serializeWifiOffer(label: "Cable tablet")) { _, body in sent = body }
        service.requestUSBProvision()
        let packet = try XCTUnwrap(W.parseWifiProvision(sent))
        service.usbResult(W.serialize(W.ProvisionResult(peerID: packet.peerID, status: .declined)))
        let declined = service.usbPairing?.phase
        guard case .failed = declined else { return XCTFail("expected a failure") }
        service.revoke(try XCTUnwrap(service.tablets.first))
        XCTAssertEqual(service.usbPairing?.phase, declined)
    }

    func testTheTabletLimitIsExplainedUntilATabletIsRemoved() throws {
        try startSharing(savedTablets: PeerStore.maxTablets)
        try request(openInvitation(), peer: 200)
        XCTAssertNil(service.problem)
        service.decide(approve: true)
        spin("problem shown") { service.problem != nil }
        XCTAssertEqual(service.problem, WifiService.tabletLimitProblem)
        XCTAssertTrue(WifiService.tabletLimitProblem.contains("64"))
        XCTAssertEqual(service.tablets.count, PeerStore.maxTablets)

        service.revoke(try XCTUnwrap(service.tablets.first))
        XCTAssertNil(service.problem)
        try request(openInvitation(), peer: 200)
        service.decide(approve: true)
        spin("saved") { service.tablets.contains { $0.label == "New tablet" } }
        XCTAssertNil(service.problem)
    }
}

/// USB modes with Wi-Fi sharing on race the USB connect against the Wi-Fi listener.
final class RacingTransportTests: XCTestCase {
    private final class FakeTransport: StreamTransport {
        let lock = NSCondition()
        var outcome: Result<any ByteStream, Error>?
        var closed = false
        var verified = false

        func connect(timeout: TimeInterval) throws -> any ByteStream {
            lock.lock()
            defer { lock.unlock() }
            while outcome == nil && !closed { lock.wait() }
            if closed && outcome == nil { throw CancellationError() }
            return try outcome!.get()
        }

        func finish(_ result: Result<any ByteStream, Error>) {
            lock.withLock {
                outcome = result
                lock.broadcast()
            }
        }

        func verifySession() throws { verified = true }

        func close() {
            lock.withLock {
                closed = true
                lock.broadcast()
            }
        }

        func usbLinkInfo() -> USBLinkInfo? { nil }
    }

    private func stream() -> any ByteStream {
        FoundationByteStream(input: InputStream(data: Data()), output: OutputStream(toMemory: ()))
    }

    private func connectAsync(_ racing: RacingTransport) -> (XCTestExpectation, () -> Result<any ByteStream, Error>?) {
        let done = expectation(description: "connect")
        var result: Result<any ByteStream, Error>?
        Thread.detachNewThread {
            result = Result { try racing.connect(timeout: 5) }
            done.fulfill()
        }
        return (done, { result })
    }

    func testUSBWinsAndCancelsTheWifiWait() throws {
        let usb = FakeTransport()
        let wifi = FakeTransport()
        let racing = RacingTransport(usb: usb, usbMode: .adb, wifiTransport: wifi)
        let (done, result) = connectAsync(racing)
        usb.finish(.success(stream()))
        wait(for: [done], timeout: 2)
        XCTAssertNotNil(try result()?.get())
        XCTAssertTrue(wifi.closed)
        XCTAssertFalse(usb.closed)
        XCTAssertEqual(racing.connectedLink, .adb)
        try racing.verifySession()
        XCTAssertTrue(usb.verified)
    }

    func testWifiWinsAfterUnplugAndCancelsUSB() throws {
        let usb = FakeTransport()
        let wifi = FakeTransport()
        let racing = RacingTransport(usb: usb, usbMode: .aoa, wifiTransport: wifi)
        let (done, result) = connectAsync(racing)
        wifi.finish(.success(stream()))
        wait(for: [done], timeout: 2)
        XCTAssertNotNil(try result()?.get())
        XCTAssertTrue(usb.closed)
        XCTAssertEqual(racing.connectedLink, .wifi)
        try racing.verifySession()
        XCTAssertTrue(wifi.verified)
        XCTAssertFalse(usb.verified)
    }

    func testUSBErrorsStillSurfaceAndEndTheWifiWait() {
        let usb = FakeTransport()
        let wifi = FakeTransport()
        let racing = RacingTransport(usb: usb, usbMode: .adb, wifiTransport: wifi)
        let (done, result) = connectAsync(racing)
        usb.finish(.failure(TransportError.multipleDevices))
        wait(for: [done], timeout: 2)
        XCTAssertThrowsError(try result()?.get()) { XCTAssertEqual($0 as? TransportError, .multipleDevices) }
        XCTAssertTrue(wifi.closed)
        XCTAssertNil(racing.connectedLink)
    }

    func testCloseCancelsBothWaits() {
        let usb = FakeTransport()
        let wifi = FakeTransport()
        let racing = RacingTransport(usb: usb, usbMode: .adb, wifiTransport: wifi)
        let (done, result) = connectAsync(racing)
        Thread.sleep(forTimeInterval: 0.05)
        racing.close()
        wait(for: [done], timeout: 2)
        XCTAssertThrowsError(try result()?.get()) { XCTAssertTrue($0 is CancellationError) }
    }

    func testSharingOffKeepsPlainUSB() {
        XCTAssertTrue(TransportMode.adb.makeTransport(wifi: nil) is AdbTransport)
        XCTAssertTrue(TransportMode.aoa.makeTransport(wifi: nil) is AoaTransport)
        XCTAssertTrue(TransportMode.wifi.makeTransport(wifi: nil) is IdleTransport)
    }
}

/// Interface override, served IPv4 list, `#<last-octet>` rows, QR rendering and settings.
final class WifiHostUITests: XCTestCase {
    private let all = [
        LocalInterface(name: "en0", address: [192, 168, 1, 123], prefixLength: 24),
        LocalInterface(name: "en0", address: LocalNetworkPolicy.parse("fe80::1")!, prefixLength: 64),
        LocalInterface(name: "bridge100", address: [192, 168, 2, 1], prefixLength: 24),
        LocalInterface(name: "utun4", address: [10, 8, 0, 2], prefixLength: 24),
        LocalInterface(name: "lo0", address: [127, 0, 0, 1], prefixLength: 8),
    ]

    func testInterfaceOverrideServesOnlyTheChosenInterface() {
        XCTAssertEqual(Set(LocalNetworkPolicy.serving(all).interfaces.map(\.name)), ["en0", "bridge100"])
        let hotspot = LocalNetworkPolicy.serving(all, selected: "bridge100")
        XCTAssertEqual(hotspot.interfaces.map(\.name), ["bridge100"])
        XCTAssertTrue(hotspot.allows("192.168.2.40"))
        XCTAssertFalse(hotspot.allows("192.168.1.40"), "en0 is no longer served")
        XCTAssertEqual(LocalNetworkPolicy.serving(all, selected: "utun4").interfaces.map(\.name), ["utun4"],
                       "an explicit choice may name a VPN interface")
        XCTAssertTrue(LocalNetworkPolicy.serving(all, selected: "lo0").interfaces.isEmpty)
        XCTAssertTrue(LocalNetworkPolicy.serving(all, selected: "en9").interfaces.isEmpty, "gone interface")
    }

    func testChoicesAndServedIPv4() {
        let choices = LocalNetworkPolicy.choices(all)
        XCTAssertEqual(choices.map(\.name), ["bridge100", "en0", "utun4"])
        XCTAssertEqual(choices.first { $0.name == "en0" }?.address, "192.168.1.123")
        XCTAssertEqual(
            LocalNetworkPolicy.serving(all).ipv4Interfaces.map(\.address), [[192, 168, 1, 123], [192, 168, 2, 1]])
    }

    func testAddressRowsHighlightTheLastOctet() throws {
        let v4 = WifiService.AddressRow(try WifiContract.parseEndpoint("192.168.1.123:27184"))
        XCTAssertEqual(v4.shorthand, "#123")
        XCTAssertEqual(v4.full, "192.168.1.123:27184")
        let v6 = WifiService.AddressRow(try WifiContract.parseEndpoint("[fd00::5]:27184"))
        XCTAssertNil(v6.shorthand)
        XCTAssertEqual(v6.full, "[fd00::5]:27184")
    }

    func testQRCodeDecodesToTheInvitationText() throws {
        let text = "otter-pair:" + String(repeating: "eyJ2IjoxLCJwaW4iOiJBQUFBIn0", count: 18)
        let image = try XCTUnwrap(PairingQRCode.image(for: text))
        XCTAssertGreaterThan(image.width, 21)
        let scaled = CIImage(cgImage: image).transformed(by: CGAffineTransform(scaleX: 8, y: 8))
        let detector = try XCTUnwrap(
            CIDetector(ofType: CIDetectorTypeQRCode, context: nil, options: [CIDetectorAccuracy: CIDetectorAccuracyHigh]))
        let decoded = detector.features(in: scaled).compactMap { ($0 as? CIQRCodeFeature)?.messageString }
        XCTAssertEqual(decoded, [text])
    }

    func testWifiSettingsKeepAutoPairAndInterface() {
        let defaults = freshDefaults()
        XCTAssertEqual(WifiSettings.load(from: defaults), WifiSettings(), "USB-era settings: all off")
        let saved = WifiSettings(sharingEnabled: true, autoPairUSB: true, interface: "bridge100")
        saved.save(to: defaults)
        XCTAssertEqual(WifiSettings.load(from: defaults), saved)
    }
}
