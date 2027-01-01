import Foundation
import Network
import Security
import XCTest

@testable import SidecarHost

/// The real `WifiListener` host state machine over TLS 1.3 on loopback, with a scripted tablet
/// (`SpikeClient`) and the identity in a throwaway folder.
final class WifiListenerTests: XCTestCase {
    private typealias W = WifiContract

    private static let files = temporaryPrivateFiles()
    private static var identity: HostIdentity!

    override class func setUp() {
        super.setUp()
        identity = try! HostIdentityStore(files: files).loadOrCreate()
    }

    override class func tearDown() {
        identity = nil
        try? FileManager.default.removeItem(at: files.directory)
        super.tearDown()
    }

    private var secrets: InMemorySecretStore!
    private var peers: PeerStore!
    private var book: InvitationBook!
    private var listener: WifiListener!
    private var pin: Data { Self.identity.pin }

    private func startHost(_ configure: (inout WifiListener.Configuration) -> Void = { _ in }) throws {
        let name = "otter-wifi-listener-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defaults.removePersistentDomain(forName: name)
        secrets = InMemorySecretStore()
        peers = PeerStore(secrets: secrets, defaults: defaults)
        book = InvitationBook(peers: peers)
        var configuration = WifiListener.Configuration()
        configuration.preferredPort = 0
        configuration.loopbackOnly = true
        configuration.stageTimeout = 3
        configure(&configuration)
        listener = WifiListener(
            identity: Self.identity, peers: peers, invitations: book, configuration: configuration,
            policy: { LocalNetworkPolicy(interfaces: []) })
        listener.log = { _ in }
        peers.onRevoke = { [listener] in listener?.revoke($0) }
        try listener.start()
        addTeardownBlock { [listener] in listener?.stop() }
    }

    // MARK: - Tablet side

    private struct Credentials {
        let peerID = WifiListener.random(16)
        let secret = WifiListener.random(32)
    }

    private func tablet(pin: Data? = nil) throws -> SpikeClient {
        let client = try SpikeClient.connect(port: listener.port, pin: pin ?? self.pin)
        addTeardownBlock { client.cancel() }
        try client.write(W.preface(features: 0))
        // Read outside the assertion, which would record a dropped connection instead of throwing.
        let preface = try client.read(W.prefaceSize)
        XCTAssertEqual(try W.parsePreface(preface).features, W.knownFeatures)
        return client
    }

    /// Connects as soon as the host has a free handshake slot; it drops connections until then.
    private func tabletOnceAdmitted(timeout: TimeInterval = 3) throws -> SpikeClient {
        let deadline = Date().addingTimeInterval(timeout)
        while true {
            do {
                return try tablet()
            } catch {
                guard Date() < deadline else { throw error }
                Thread.sleep(forTimeInterval: 0.01)
            }
        }
    }

    private func openInvitation() throws -> W.Invitation {
        let text = try book.create(pin: pin, endpoints: [try W.parseEndpoint("127.0.0.1:\(listener.port)")], label: "Mac")
        return try W.parseInvitation(text, now: UInt64(Date().timeIntervalSince1970))
    }

    private func pairRequest(_ invitation: W.Invitation, _ credentials: Credentials, token: Data? = nil) -> W.Object {
        W.message("pair_request", [
            "invitation_id": .string(W.base64url(invitation.id)),
            "token": .string(W.base64url(token ?? invitation.token)),
            "peer_id": .string(W.base64url(credentials.peerID)),
            "secret": .string(W.base64url(credentials.secret)),
            "label": .string("Galaxy Tab"),
        ])
    }

    private func error(_ code: String, retryAfter: UInt64? = nil) -> W.Object {
        var fields: W.Object = ["code": .string(code)]
        if let retryAfter { fields["retry_after_ms"] = .integer(retryAfter) }
        return W.message("error", fields)
    }

    /// Waits until the host shows the approval prompt.
    private func waitForPrompt() {
        let deadline = Date().addingTimeInterval(3)
        while book.current()?.pending == nil && Date() < deadline { Thread.sleep(forTimeInterval: 0.01) }
        XCTAssertNotNil(book.current()?.pending, "approval prompt")
    }

    /// A `StreamSession` stand-in waiting for the slot, like `WifiTransport.connect`.
    private final class Consumer {
        private let done = DispatchSemaphore(value: 0)
        private var result: Result<WifiListener.Session, Error>?
        private var cancelled = false
        private let lock = NSLock()

        /// Returns once the listener counts this consumer as waiting: `nextSession` first asks
        /// `isCancelled` after registering.
        init(_ listener: WifiListener) {
            let registered = DispatchSemaphore(value: 0)
            Thread.detachNewThread { [self] in
                let outcome = Result {
                    try listener.nextSession(isCancelled: {
                        registered.signal()
                        return self.lock.withLock { self.cancelled }
                    })
                }
                lock.withLock { result = outcome }
                registered.signal()  // a session was ready at once
                done.signal()
            }
            XCTAssertEqual(registered.wait(timeout: .now() + 3), .success, "consumer registered")
        }

        func session(timeout: TimeInterval = 5) throws -> WifiListener.Session {
            guard done.wait(timeout: .now() + timeout) == .success else { throw SpikeClient.Failure.timeout }
            return try lock.withLock { result! }.get()
        }

        func cancel() { lock.withLock { cancelled = true } }
    }

    private func consumer() -> Consumer {
        let consumer = Consumer(listener)
        addTeardownBlock { consumer.cancel() }
        return consumer
    }

    /// The host ended the connection in order: the end of the stream, with no byte before it, and
    /// neither a reset nor a read that merely timed out.
    private func expectClosed(_ client: SpikeClient, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertThrowsError(try client.read(1), file: file, line: line) {
            guard case SpikeClient.Failure.closed = $0 else {
                return XCTFail("expected a clean close, got \($0)", file: file, line: line)
            }
        }
    }

    // MARK: - Pairing

    func testPINPairApprovalThenReconnect() throws {
        try startHost()
        let consumer = consumer()
        _ = try openInvitation()
        let code = try XCTUnwrap(book.current()?.code)
        let me = Credentials()
        let tab = try tablet()
        try tab.send(W.message("pin_pair_start", ["peer_id": .string(W.base64url(me.peerID))]))
        let challenge = try tab.receive()
        guard case .string(let session)? = challenge["session_id"],
              case .string(let nonce)? = challenge["nonce"] else { return XCTFail("expected challenge") }
        let mac = try W.pinMAC(code: code, pin: pin, peerID: me.peerID,
                               sessionID: W.decodeBase64url(session), nonce: W.decodeBase64url(nonce))
        try tab.send(W.message("pin_pair_request", [
            "peer_id": .string(W.base64url(me.peerID)), "secret": .string(W.base64url(me.secret)),
            "mac": .string(W.base64url(mac)), "label": .string("Tablet"),
        ]))
        XCTAssertEqual(try tab.receive(), W.message("pair_pending"))
        XCTAssertFalse(peers.isTrusted(me.peerID))
        book.decide(approve: true)
        XCTAssertEqual(try tab.receive(), W.message("pair_accepted"))
        let next = try tablet()
        XCTAssertEqual(try next.authenticate(peerID: me.peerID, secret: me.secret, pin: pin), W.message("session_ready"))
        XCTAssertEqual(try consumer.session().peerID, me.peerID)
    }

    func testFreshPairingThenConnectOnTheSameConnectionReachesHello() throws {
        try startHost()
        let consumer = consumer()
        let invitation = try openInvitation()
        let me = Credentials()
        let tab = try tablet()
        try tab.send(pairRequest(invitation, me))
        XCTAssertEqual(try tab.receive(), W.message("pair_pending"))
        waitForPrompt()
        XCTAssertEqual(book.current()?.pending?.label, "Galaxy Tab")
        XCTAssertFalse(peers.isTrusted(me.peerID), "nothing is trusted before approval")
        book.decide(approve: true)
        XCTAssertEqual(try tab.receive(), W.message("pair_accepted"))
        XCTAssertTrue(peers.isTrusted(me.peerID))
        XCTAssertEqual(try tab.authenticate(peerID: me.peerID, secret: me.secret, pin: pin), W.message("session_ready"))

        let session = try consumer.session()
        XCTAssertEqual(session.peerID, me.peerID)
        XCTAssertEqual(session.label, "Galaxy Tab")
        XCTAssertEqual(listener.activePeer, me.peerID)
        XCTAssertEqual(session.localEndpoint?.address, Data([127, 0, 0, 1]))
        XCTAssertEqual(listener.activeLocalEndpoint, session.localEndpoint)
        try tab.write(SpikeHost.hello)
        XCTAssertEqual(try session.stream.readExact(count: SpikeHost.hello.count, deadline: nil, isCancelled: { false }), SpikeHost.hello)
        XCTAssertNotNil(peers.tablets.first?.lastConnectedAt)
    }

    func testLocalEndpointMatchesInterfaceAddressesAndNames() throws {
        func local(_ host: NWEndpoint.Host, path: String? = nil) -> ActiveLocalEndpoint? {
            WifiListener.localEndpoint(of: .hostPort(host: host, port: 27184), pathInterfaceName: path)
        }
        let v4 = Data([192, 168, 1, 10])
        for host: NWEndpoint.Host in [
            .ipv4(try XCTUnwrap(IPv4Address("192.168.1.10"))),
            .ipv6(try XCTUnwrap(IPv6Address("::ffff:192.168.1.10"))),
        ] {
            XCTAssertEqual(local(host), ActiveLocalEndpoint(address: v4, interfaceName: nil))
            XCTAssertEqual(local(host, path: "en0"), ActiveLocalEndpoint(address: v4, interfaceName: "en0"))
        }
        for text in ["fd00:1::10", "fe80::1"] {
            let expected = Data(try XCTUnwrap(LocalNetworkPolicy.parse(text)))
            XCTAssertEqual(
                local(.ipv6(try XCTUnwrap(IPv6Address(text))), path: "en0"),
                ActiveLocalEndpoint(address: expected, interfaceName: "en0"))
        }
        // The address's own zone comes before the path's interface.
        let bare = Data(try XCTUnwrap(LocalNetworkPolicy.parse("fe80::1")))
        XCTAssertEqual(
            local(.ipv6(try XCTUnwrap(IPv6Address("fe80::1%lo0"))), path: "en7"),
            ActiveLocalEndpoint(address: bare, interfaceName: "lo0"))
        XCTAssertNil(local(.name("mac.local", nil), path: "en0"))
        XCTAssertNil(WifiListener.localEndpoint(of: .unix(path: "/tmp/otter"), pathInterfaceName: "en0"))
    }

    func testDeclinedPairingIsRejectedAndNothingIsTrusted() throws {
        try startHost()
        let invitation = try openInvitation()
        let me = Credentials()
        let tab = try tablet()
        try tab.send(pairRequest(invitation, me))
        XCTAssertEqual(try tab.receive(), W.message("pair_pending"))
        waitForPrompt()
        book.decide(approve: false)
        XCTAssertEqual(try tab.receive(), error("rejected"))
        expectClosed(tab)
        XCTAssertFalse(peers.isTrusted(me.peerID))
        XCTAssertTrue(peers.tablets.isEmpty)
    }

    func testExpiryWhileWaitingRejectsAndExpiredInvitationIsRefused() throws {
        try startHost()
        // Opened 119.5 s ago: half a second left.
        let text = try book.create(
            pin: pin, endpoints: [try W.parseEndpoint("127.0.0.1:1")], label: "Mac", now: Date().addingTimeInterval(-119.5))
        let invitation = try W.parseInvitation(text, now: UInt64(Date().timeIntervalSince1970))
        let tab = try tablet()
        try tab.send(pairRequest(invitation, Credentials()))
        XCTAssertEqual(try tab.receive(), W.message("pair_pending"))
        XCTAssertEqual(try tab.receive(), error("rejected"))
        let late = try tablet()
        try late.send(pairRequest(invitation, Credentials()))
        XCTAssertEqual(try late.receive(), error("expired_invitation"))
        XCTAssertTrue(peers.tablets.isEmpty)
    }

    func testCompetingTabletGetsBusyAndWrongTokenIsInvalid() throws {
        try startHost()
        let invitation = try openInvitation()
        let first = try tablet()
        try first.send(pairRequest(invitation, Credentials()))
        XCTAssertEqual(try first.receive(), W.message("pair_pending"))
        waitForPrompt()

        let rival = try tablet()
        try rival.send(pairRequest(invitation, Credentials()))
        XCTAssertEqual(try rival.receive(), error("busy"))
        let guesser = try tablet()
        try guesser.send(pairRequest(invitation, Credentials(), token: WifiListener.random(32)))
        XCTAssertEqual(try guesser.receive(), error("invalid_token"))
        XCTAssertEqual(book.current()?.pending?.label, "Galaxy Tab", "the first request still waits")
    }

    func testReusedTokenAfterPairingIsExpired() throws {
        try startHost()
        let invitation = try openInvitation()
        let me = Credentials()
        let tab = try tablet()
        try tab.send(pairRequest(invitation, me))
        _ = try tab.receive()
        waitForPrompt()
        book.decide(approve: true)
        XCTAssertEqual(try tab.receive(), W.message("pair_accepted"))
        tab.cancel()

        let again = try tablet()
        try again.send(pairRequest(invitation, Credentials()))
        XCTAssertEqual(try again.receive(), error("expired_invitation"))
    }

    func testMessageWhileWaitingForApprovalIsAProtocolError() throws {
        try startHost()
        let invitation = try openInvitation()
        let me = Credentials()
        let tab = try tablet()
        try tab.send(pairRequest(invitation, me))
        XCTAssertEqual(try tab.receive(), W.message("pair_pending"))
        try tab.send(W.message("connect_request", ["peer_id": .string(W.base64url(me.peerID))]))
        XCTAssertEqual(try tab.receive(), error("protocol_error"))
    }

    /// The tablet stored its pending credentials, sent `pair_request`, and lost the connection
    /// before `pair_accepted`. After approval it proves the same credentials with `connect_request`.
    func testLostPairAcceptedRecoversWithConnectRequest() throws {
        try startHost()
        let consumer = consumer()
        let invitation = try openInvitation()
        let me = Credentials()
        let tab = try tablet()
        try tab.send(pairRequest(invitation, me))
        XCTAssertEqual(try tab.receive(), W.message("pair_pending"))
        waitForPrompt()
        tab.cancel()
        Thread.sleep(forTimeInterval: 0.3)
        XCTAssertNotNil(book.current()?.pending, "the reservation outlives the connection")
        book.decide(approve: true)

        let retry = try tablet()
        XCTAssertEqual(try retry.authenticate(peerID: me.peerID, secret: me.secret, pin: pin), W.message("session_ready"))
        XCTAssertEqual(try consumer.session().peerID, me.peerID)
    }

    /// The same tablet retrying `pair_request` while still waiting is idempotent.
    func testRepeatedPairRequestFromTheSameTabletKeepsWaiting() throws {
        try startHost()
        let invitation = try openInvitation()
        let me = Credentials()
        let tab = try tablet()
        try tab.send(pairRequest(invitation, me))
        _ = try tab.receive()
        waitForPrompt()
        tab.cancel()
        let retry = try tablet()
        try retry.send(pairRequest(invitation, me))
        XCTAssertEqual(try retry.receive(), W.message("pair_pending"))
        book.decide(approve: true)
        XCTAssertEqual(try retry.receive(), W.message("pair_accepted"))
    }

    /// A pairing request naming a saved tablet must not replace that tablet's secret.
    func testPairingAnAlreadyPairedPeerIsRejectedAndKeepsItsSecret() throws {
        try startHost()
        let saved = try paired()
        let invitation = try openInvitation()
        let tab = try tablet()
        var request = pairRequest(invitation, Credentials())
        request["peer_id"] = .string(W.base64url(saved.peerID))
        try tab.send(request)
        XCTAssertEqual(try tab.receive(), error("rejected"))
        XCTAssertNil(book.current()?.pending, "no approval prompt")
        XCTAssertEqual(peers.secret(for: saved.peerID), saved.secret)
    }

    /// A secret that can't be read for a moment doesn't make a saved tablet look new.
    func testPairingASavedPeerIsRejectedWhileItsSecretIsUnreadable() throws {
        try startHost()
        let saved = try paired()
        let before = peers.tablets
        let invitation = try openInvitation()
        secrets.failReads = true
        XCTAssertNil(peers.secret(for: saved.peerID), "the read fails")
        let tab = try tablet()
        var request = pairRequest(invitation, Credentials())
        request["peer_id"] = .string(W.base64url(saved.peerID))
        try tab.send(request)
        XCTAssertEqual(try tab.receive(), error("rejected"))
        XCTAssertNil(book.current()?.pending, "no approval prompt")
        book.decide(approve: true)  // nothing is reserved, so nothing can be committed
        secrets.failReads = false
        XCTAssertEqual(peers.secret(for: saved.peerID), saved.secret)
        XCTAssertEqual(peers.tablets, before)
    }

    /// The 65th tablet may ask, but approving it saves nothing and the tablet hears `rejected`.
    func testApprovingATabletOverTheLimitIsRejected() throws {
        try startHost()
        let saved = try (0..<PeerStore.maxTablets).map { _ in try paired() }
        var failures: [PeerStore.CommitError?] = []
        book.onCommitFailure = { failures.append($0 as? PeerStore.CommitError) }
        let me = Credentials()
        func ask() throws -> SpikeClient {
            let invitation = try openInvitation()
            let tab = try tablet()
            try tab.send(pairRequest(invitation, me))
            XCTAssertEqual(try tab.receive(), W.message("pair_pending"))
            waitForPrompt()
            book.decide(approve: true)
            return tab
        }
        let refused = try ask()
        XCTAssertEqual(try refused.receive(), error("rejected"))
        expectClosed(refused)
        XCTAssertEqual(failures, [.full])
        XCTAssertFalse(peers.isPaired(me.peerID))
        XCTAssertEqual(peers.tablets.count, PeerStore.maxTablets)

        peers.revoke(saved[0].peerID)
        XCTAssertEqual(try ask().receive(), W.message("pair_accepted"))
        XCTAssertTrue(peers.isTrusted(me.peerID))
        XCTAssertEqual(failures, [.full])
    }

    // MARK: - Hostile input

    func testBadAuthFrameLengthsAreProtocolErrorsBeforeTheBody() throws {
        try startHost()
        for length in [0, UInt32(W.maxAuthMessage) + 1, .max] {
            let tab = try tablet()
            var header = Data()
            header.appendUInt32LE(length)
            try tab.write(header)  // no body follows
            XCTAssertEqual(try tab.receive(), error("protocol_error"), "length \(length)")
            expectClosed(tab)
        }
        XCTAssertNil(listener.activePeer)
    }

    func testVanishingMidMessageFreesTheHandshakeSlot() throws {
        try startHost {
            $0.maxPendingPerAddress = 1
            $0.stageTimeout = 10  // longer than the retries below, so only the disconnect frees the slot
        }
        let me = try paired()
        let tab = try tablet()
        try tab.write(Data([40, 0, 0, 0, 0x7B]))
        tab.cancel()
        let consumer = consumer()
        let next = try tabletOnceAdmitted()
        XCTAssertEqual(try next.authenticate(peerID: me.peerID, secret: me.secret, pin: pin), W.message("session_ready"))
        XCTAssertEqual(try consumer.session().peerID, me.peerID)
    }

    func testTheSameTabletReconnectsAfterItsSessionIsReleased() throws {
        try startHost()
        let me = try paired()
        for _ in 0..<3 {
            let consumer = consumer()
            let tab = try tablet()
            XCTAssertEqual(try tab.authenticate(peerID: me.peerID, secret: me.secret, pin: pin), W.message("session_ready"))
            listener.release(try consumer.session())
            expectClosed(tab)
        }
        XCTAssertNil(listener.activePeer)
        XCTAssertNil(listener.activeLocalEndpoint)
    }

    func testRefusedAttemptsDoNotExtendTheLimitAndExpiredKeysAreDropped() {
        var events = RecentEvents<String>()
        let start = Date(timeIntervalSince1970: 1_800_000_000)
        events.record("a", now: start)
        events.record("a", now: start.addingTimeInterval(30))
        XCTAssertEqual(events.count("a", now: start.addingTimeInterval(59)), 2)
        XCTAssertEqual(events.count("a", now: start.addingTimeInterval(60)), 1)
        for id in 0..<100 { XCTAssertEqual(events.count("unknown \(id)", now: start), 0) }
        XCTAssertEqual(events.keyCount, 1, "asking stores nothing")
        events.record("b", now: start.addingTimeInterval(120))
        XCTAssertEqual(events.keyCount, 1, "a's entries expired")
    }

    /// Over the limit, retries are refused without counting, so the count stays where it was.
    func testConnectionsOverTheAddressLimitAreRefused() throws {
        try startHost { $0.maxAttemptsPerAddressPerMinute = 2 }
        for _ in 0..<2 { try tablet().cancel() }
        for _ in 0..<3 {
            XCTAssertThrowsError(try SpikeClient.connect(port: listener.port, pin: pin).read(W.prefaceSize))
        }
        XCTAssertEqual(listener.recentAttempts(from: "127.0.0.1"), 2)
    }

    // MARK: - Reconnect

    private func paired() throws -> Credentials {
        let me = Credentials()
        try peers.commit(peerID: me.peerID, secret: me.secret, label: "Saved Tab")
        return me
    }

    func testSavedTabletReconnectsAndReachesHello() throws {
        try startHost()
        let me = try paired()
        let consumer = consumer()
        let tab = try tablet()
        XCTAssertEqual(try tab.authenticate(peerID: me.peerID, secret: me.secret, pin: pin), W.message("session_ready"))
        let session = try consumer.session()
        XCTAssertEqual(session.label, "Saved Tab")
        XCTAssertEqual(session.stream.features, 0)
        try tab.write(SpikeHost.hello)
        XCTAssertEqual(try session.stream.readExact(count: SpikeHost.hello.count, deadline: nil, isCancelled: { false }), SpikeHost.hello)
        // Released sessions free the slot and close the stream.
        listener.release(session)
        XCTAssertNil(listener.activePeer)
        expectClosed(tab)
    }

    func testWrongPinFailsTLS() throws {
        try startHost()
        var wrong = pin
        wrong[0] ^= 1
        XCTAssertThrowsError(try SpikeClient.connect(port: listener.port, pin: wrong))
    }

    func testInvalidProofIsRefusedAndRateLimited() throws {
        try startHost { $0.maxProofFailuresPerPeerPerMinute = 2 }
        let me = try paired()
        for _ in 0..<2 {
            let tab = try tablet()
            XCTAssertEqual(
                try tab.authenticate(peerID: me.peerID, secret: WifiListener.random(32), pin: pin), error("invalid_proof"))
        }
        let tab = try tablet()
        XCTAssertEqual(
            try tab.authenticate(peerID: me.peerID, secret: me.secret, pin: pin), error("rate_limited", retryAfter: 60_000))
    }

    func testReplayedProofFailsAgainstAFreshChallenge() throws {
        try startHost()
        let me = try paired()
        let tab = try tablet()
        try tab.send(W.message("connect_request", ["peer_id": .string(W.base64url(me.peerID))]))
        let first = try tab.receive()
        guard case .string(let session)? = first["session_id"], case .string(let nonce)? = first["nonce"] else {
            return XCTFail("no challenge")
        }
        let captured = try W.proofMAC(
            secret: me.secret, pin: pin, peerID: me.peerID, sessionID: W.decodeBase64url(session),
            nonce: W.decodeBase64url(nonce))
        tab.cancel()

        let attacker = try tablet()
        try attacker.send(W.message("connect_request", ["peer_id": .string(W.base64url(me.peerID))]))
        let second = try attacker.receive()
        XCTAssertNotEqual(second["nonce"], first["nonce"])
        XCTAssertNotEqual(second["session_id"], first["session_id"])
        try attacker.send(W.message("proof", ["mac": .string(W.base64url(captured))]))
        XCTAssertEqual(try attacker.receive(), error("invalid_proof"))
    }

    func testUnknownOrRevokedTabletIsRevokedBeforeAuth() throws {
        try startHost()
        let stranger = try tablet()
        XCTAssertEqual(
            try stranger.authenticate(peerID: WifiListener.random(16), secret: WifiListener.random(32), pin: pin),
            error("revoked"))
        let me = try paired()
        peers.revoke(me.peerID)
        let tab = try tablet()
        XCTAssertEqual(try tab.authenticate(peerID: me.peerID, secret: me.secret, pin: pin), error("revoked"))
    }

    func testRevokingTheStreamingTabletEndsItsSession() throws {
        try startHost()
        let me = try paired()
        let consumer = consumer()
        let tab = try tablet()
        XCTAssertEqual(try tab.authenticate(peerID: me.peerID, secret: me.secret, pin: pin), W.message("session_ready"))
        let session = try consumer.session()
        peers.revoke(me.peerID)
        XCTAssertNil(listener.activePeer)
        XCTAssertNil(listener.activeLocalEndpoint)
        XCTAssertTrue(session.stream.isFinished)
        expectClosed(tab)
    }

    func testSecondTabletGetsBusyWithoutPreemptingTheFirst() throws {
        try startHost()
        let first = try paired()
        let second = try paired()
        let consumer = consumer()
        let tabA = try tablet()
        XCTAssertEqual(try tabA.authenticate(peerID: first.peerID, secret: first.secret, pin: pin), W.message("session_ready"))
        let session = try consumer.session()
        _ = self.consumer()  // the next session is already waiting; the slot is still taken

        let tabB = try tablet()
        XCTAssertEqual(
            try tabB.authenticate(peerID: second.peerID, secret: second.secret, pin: pin), error("busy", retryAfter: 3000))
        XCTAssertEqual(listener.activePeer, first.peerID)
        XCTAssertFalse(session.stream.isFinished)
        try tabA.write(SpikeHost.hello)
        XCTAssertEqual(try session.stream.readExact(count: SpikeHost.hello.count, deadline: nil, isCancelled: { false }), SpikeHost.hello)
    }

    func testNoWaitingSessionMeansBusy() throws {
        try startHost()
        let me = try paired()
        let tab = try tablet()
        XCTAssertEqual(try tab.authenticate(peerID: me.peerID, secret: me.secret, pin: pin), error("busy", retryAfter: 3000))
    }

    func testMediaBeforeSessionReadyIsAProtocolError() throws {
        try startHost()
        let tab = try tablet()
        try tab.write(SpikeHost.hello)  // a binary HELLO packet instead of an auth message
        XCTAssertEqual(try tab.receive(), error("protocol_error"))
        expectClosed(tab)

        let me = try paired()
        let late = try tablet()
        try late.send(W.message("connect_request", ["peer_id": .string(W.base64url(me.peerID))]))
        _ = try late.receive()
        try late.write(SpikeHost.hello)  // media instead of proof
        XCTAssertEqual(try late.receive(), error("protocol_error"))
    }

    /// Sends `extra` in the same write as a valid proof. With `afterProof`, it is a write of its own,
    /// and so a separate TLS record, once that returns.
    private func prove(
        _ me: Credentials, followedBy extra: Data, afterProof: (() -> Void)? = nil, on tab: SpikeClient
    ) throws -> W.Object {
        try tab.send(W.message("connect_request", ["peer_id": .string(W.base64url(me.peerID))]))
        let challenge = try tab.receive()
        guard case .string(let session)? = challenge["session_id"], case .string(let nonce)? = challenge["nonce"]
        else { return challenge }
        let mac = try W.proofMAC(
            secret: me.secret, pin: pin, peerID: me.peerID, sessionID: W.decodeBase64url(session),
            nonce: W.decodeBase64url(nonce))
        let proof = try W.encodeMessage(W.message("proof", ["mac": .string(W.base64url(mac))]))
        if let afterProof {
            try tab.write(proof)
            afterProof()
            try tab.write(extra)
        } else {
            try tab.write(proof + extra)
        }
        return try tab.receive()
    }

    func testBytesSentBeforeSessionReadyAreAProtocolErrorAndLeaveTheSlotFree() throws {
        try startHost()
        let me = try paired()
        let consumer = consumer()
        for extra in [Data([0]), SpikeHost.hello] {
            let eager = try tablet()
            XCTAssertEqual(try prove(me, followedBy: extra, on: eager), error("protocol_error"))
            expectClosed(eager)
            XCTAssertNil(listener.activePeer)
        }
        XCTAssertNil(peers.tablets.first?.lastConnectedAt)
        // The session still waits, and the same tablet gets it once it behaves.
        let tab = try tablet()
        XCTAssertEqual(try prove(me, followedBy: Data(), on: tab), W.message("session_ready"))
        XCTAssertEqual(try consumer.session().peerID, me.peerID)
    }

    /// The early bytes come in a TLS record of their own, sent after the host has read the proof, so
    /// no read of the proof can bring them along. The host is held where it checks trust again until
    /// they have been sent and had time to arrive.
    func testASeparateRecordSentBeforeSessionReadyIsAProtocolError() throws {
        try startHost()
        let me = try paired()
        let consumer = consumer()
        for extra in [Data([0]), SpikeHost.hello] {
            let eager = try tablet()
            let proofRead = DispatchSemaphore(value: 0)
            var reads = 0
            secrets.onRead = {
                reads += 1  // the first is before the challenge, the second after the proof
                guard reads == 2 else { return }
                proofRead.signal()
                Thread.sleep(forTimeInterval: 0.5)
            }
            let reply = try prove(
                me, followedBy: extra,
                afterProof: { XCTAssertEqual(proofRead.wait(timeout: .now() + 3), .success, "proof read") }, on: eager)
            XCTAssertEqual(reply, error("protocol_error"))
            expectClosed(eager)
            XCTAssertNil(listener.activePeer)
        }
        secrets.onRead = {}
        let tab = try tablet()
        XCTAssertEqual(try prove(me, followedBy: Data(), on: tab), W.message("session_ready"))
        XCTAssertEqual(try consumer.session().peerID, me.peerID)
    }

    /// As on the other hosts, `busy` is decided before early bytes are looked at.
    func testBusyComesBeforeTheEarlyBytesCheck() throws {
        try startHost()
        let me = try paired()
        XCTAssertEqual(try prove(me, followedBy: Data([0]), on: tablet()), error("busy", retryAfter: 3000))
    }

    func testStalledHandshakeTimesOut() throws {
        try startHost { $0.stageTimeout = 0.5 }
        let client = try SpikeClient.connect(port: listener.port, pin: pin)
        addTeardownBlock { client.cancel() }
        _ = try client.read(W.prefaceSize)
        let started = Date()
        expectClosed(client)  // no preface from the tablet
        XCTAssertLessThan(Date().timeIntervalSince(started), 3)
    }

    func testPendingHandshakesPerAddressAreLimited() throws {
        try startHost { $0.maxPendingPerAddress = 2 }
        let a = try SpikeClient.connect(port: listener.port, pin: pin)
        let b = try SpikeClient.connect(port: listener.port, pin: pin)
        addTeardownBlock { a.cancel(); b.cancel() }
        _ = try a.read(W.prefaceSize)
        _ = try b.read(W.prefaceSize)
        XCTAssertThrowsError(try SpikeClient.connect(port: listener.port, pin: pin).read(W.prefaceSize))
    }

    /// `StreamSession`'s view: `WifiTransport.connect` returns the authenticated stream, and
    /// `close` both unblocks a waiting connect and frees the slot.
    func testWifiTransportHandsOverAndReleasesTheStream() throws {
        try startHost()
        let me = try paired()
        let transport = WifiTransport(listener: listener)
        let connected = DispatchSemaphore(value: 0)
        var stream: (any ByteStream)?
        Thread.detachNewThread {
            stream = try? transport.connect(timeout: 1)
            connected.signal()
        }
        Thread.sleep(forTimeInterval: 1.2)  // the timeout does not apply on Wi-Fi
        let tab = try tablet()
        XCTAssertEqual(try tab.authenticate(peerID: me.peerID, secret: me.secret, pin: pin), W.message("session_ready"))
        XCTAssertEqual(connected.wait(timeout: .now() + 5), .success)
        XCTAssertEqual(transport.peerLabel, "Saved Tab")
        try tab.write(SpikeHost.hello)
        XCTAssertEqual(try stream?.readExact(count: SpikeHost.hello.count, deadline: nil, isCancelled: { false }), SpikeHost.hello)
        transport.close()
        XCTAssertNil(listener.activePeer)
        expectClosed(tab)

        let idle = WifiTransport(listener: listener)
        let cancelled = DispatchSemaphore(value: 0)
        var outcome: Result<any ByteStream, Error>?
        Thread.detachNewThread {
            outcome = Result { try idle.connect(timeout: 60) }
            cancelled.signal()
        }
        Thread.sleep(forTimeInterval: 0.1)
        idle.close()
        XCTAssertEqual(cancelled.wait(timeout: .now() + 2), .success)
        XCTAssertTrue(outcome.map { if case .failure = $0 { return true } else { return false } } ?? false)
    }

    func testStoppingSharingEndsHandshakesAndSessions() throws {
        try startHost()
        let me = try paired()
        let consumer = consumer()
        let tab = try tablet()
        XCTAssertEqual(try tab.authenticate(peerID: me.peerID, secret: me.secret, pin: pin), W.message("session_ready"))
        let session = try consumer.session()
        let waiting = try tablet()
        listener.stop()
        XCTAssertTrue(session.stream.isFinished)
        expectClosed(tab)
        expectClosed(waiting)
    }
}
