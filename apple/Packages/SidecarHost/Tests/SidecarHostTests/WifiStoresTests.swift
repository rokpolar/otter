import Foundation
import XCTest

@testable import SidecarHost

private func bytes(_ count: Int, _ value: UInt8) -> Data { Data(repeating: value, count: count) }

private func freshDefaults() -> UserDefaults {
    let name = "otter-wifi-tests-\(UUID().uuidString)"
    let defaults = UserDefaults(suiteName: name)!
    defaults.removePersistentDomain(forName: name)
    return defaults
}

/// The pairing transaction of docs/WIFI-PROTOCOL.md: one reservation per invitation, an explicit
/// approval that commits before anything is accepted, and cleanup on reject, cancel and expiry.
final class InvitationBookTests: XCTestCase {
    private typealias W = WifiContract
    private let pin = bytes(32, 9)
    private var committed: [(Data, Data, String)] = []
    private var commitFails = false

    private func book() -> InvitationBook {
        InvitationBook { [unowned self] peer, secret, label in
            if commitFails { throw NSError(domain: "test", code: 1) }
            committed.append((peer, secret, label))
        }
    }

    private func open(_ book: InvitationBook, now: Date = Date()) throws -> W.Invitation {
        let text = try book.create(
            pin: pin, endpoints: [try W.parseEndpoint("192.168.1.10:27184")], label: "Mac", now: now)
        XCTAssertTrue(text.hasPrefix("otter-pair:"))
        return try W.parseInvitation(text, now: UInt64(now.timeIntervalSince1970))
    }

    func testChannelBoundPINAndLockout() throws {
        let book = book()
        let first = try open(book)
        let peer = bytes(16, 1), session = bytes(16, 2), nonce = bytes(32, 3)
        func attempt(_ id: Data, _ code: String, _ key: Data) throws -> Bool {
            let mac = try W.pinMAC(code: code, pin: key, peerID: peer, sessionID: session, nonce: nonce)
            return try book.reserveWithPin(invitationID: id, peerID: peer, secret: bytes(32, 4),
                                           label: "Tablet", sessionID: session, nonce: nonce, mac: mac)
        }
        let code = try XCTUnwrap(book.current()?.code)
        XCTAssertEqual(code.count, 6)
        let wrong = code == "000000" ? "000001" : "000000"
        for i in 0..<5 {
            XCTAssertNotNil(book.current())
            XCTAssertThrowsError(try attempt(first.id, i == 0 ? code : wrong, i == 0 ? bytes(32, 8) : pin)) {
                XCTAssertEqual(($0 as? W.Failure)?.code, "invalid_token")
            }
        }
        XCTAssertNil(book.current())
        XCTAssertThrowsError(try book.reserve(invitationID: first.id, token: first.token,
                                              peerID: peer, secret: nonce, label: "Tablet"))
        let second = try open(book)
        let next = try XCTUnwrap(book.current()?.code)
        XCTAssertThrowsError(try attempt(first.id, code, pin))
        XCTAssertTrue(try attempt(second.id, next, pin))
        XCTAssertFalse(try attempt(second.id, next, pin))
        XCTAssertThrowsError(try book.pinInvitation(for: bytes(16, 5)))
        book.decide(approve: true)
        XCTAssertEqual(committed.count, 1)
    }

    func testInvitationLastsTwoMinutesAndCarriesThePin() throws {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let invitation = try open(book(), now: now)
        XCTAssertEqual(invitation.expires, 1_800_000_120)
        XCTAssertEqual(invitation.pin, pin)
    }

    func testReservationIsIdempotentForTheSamePeerAndBusyForOthers() throws {
        let book = book()
        let invitation = try open(book)
        XCTAssertTrue(try book.reserve(
            invitationID: invitation.id, token: invitation.token, peerID: bytes(16, 1), secret: bytes(32, 1), label: "A"))
        XCTAssertFalse(try book.reserve(
            invitationID: invitation.id, token: invitation.token, peerID: bytes(16, 1), secret: bytes(32, 1), label: "A"))
        XCTAssertEqual(book.current()?.pending, InvitationBook.PendingApproval(label: "A"))
        assertCode("busy") {
            try book.reserve(
                invitationID: invitation.id, token: invitation.token, peerID: bytes(16, 2), secret: bytes(32, 2), label: "B")
        }
        // Same peer ID with another secret is a competitor too.
        assertCode("busy") {
            try book.reserve(
                invitationID: invitation.id, token: invitation.token, peerID: bytes(16, 1), secret: bytes(32, 3), label: "A")
        }
        XCTAssertEqual(book.outcome(for: bytes(16, 1)), .waiting)
        XCTAssertEqual(book.outcome(for: bytes(16, 2)), .rejected)
    }

    func testWrongTokenAndUnknownInvitationAreRefused() throws {
        let book = book()
        let invitation = try open(book)
        assertCode("invalid_token") {
            try book.reserve(
                invitationID: invitation.id, token: bytes(32, 0), peerID: bytes(16, 1), secret: bytes(32, 1), label: "A")
        }
        assertCode("expired_invitation") {
            try book.reserve(
                invitationID: bytes(16, 0), token: invitation.token, peerID: bytes(16, 1), secret: bytes(32, 1), label: "A")
        }
    }

    func testApprovalCommitsBeforeAcceptingAndTheTokenIsSpent() throws {
        let book = book()
        let invitation = try open(book)
        try book.reserve(
            invitationID: invitation.id, token: invitation.token, peerID: bytes(16, 1), secret: bytes(32, 7), label: "Tab")
        XCTAssertTrue(committed.isEmpty)
        book.decide(approve: true)
        XCTAssertEqual(committed.count, 1)
        XCTAssertEqual(committed.first?.0, bytes(16, 1))
        XCTAssertEqual(committed.first?.1, bytes(32, 7))
        XCTAssertEqual(book.outcome(for: bytes(16, 1)), .accepted)
        XCTAssertNil(book.current())
        assertCode("expired_invitation") {
            try book.reserve(
                invitationID: invitation.id, token: invitation.token, peerID: bytes(16, 1), secret: bytes(32, 7), label: "Tab")
        }
    }

    func testFailedCommitIsARejection() throws {
        let book = book()
        commitFails = true
        let invitation = try open(book)
        try book.reserve(
            invitationID: invitation.id, token: invitation.token, peerID: bytes(16, 1), secret: bytes(32, 1), label: "A")
        book.decide(approve: true)
        XCTAssertEqual(book.outcome(for: bytes(16, 1)), .rejected)
    }

    func testDeclineCancelAndExpiryReject() throws {
        for ending in ["decline", "cancel", "expire", "replace"] {
            let book = book()
            let start = Date()
            let invitation = try open(book, now: start)
            try book.reserve(
                invitationID: invitation.id, token: invitation.token, peerID: bytes(16, 1), secret: bytes(32, 1),
                label: "A", now: start)
            switch ending {
            case "decline": book.decide(approve: false)
            case "cancel": book.cancel()
            case "expire": XCTAssertNil(book.current(now: start.addingTimeInterval(120)))
            default: _ = try open(book)
            }
            XCTAssertEqual(book.outcome(for: bytes(16, 1)), .rejected, ending)
            XCTAssertTrue(committed.isEmpty, ending)
            // A late approval after expiry or cancel commits nothing.
            book.decide(approve: true)
            XCTAssertTrue(committed.isEmpty, ending)
        }
    }

    func testExpiredInvitationRefusesNewRequests() throws {
        let book = book()
        let start = Date()
        let invitation = try open(book, now: start)
        assertCode("expired_invitation") {
            try book.reserve(
                invitationID: invitation.id, token: invitation.token, peerID: bytes(16, 1), secret: bytes(32, 1),
                label: "A", now: start.addingTimeInterval(121))
        }
    }

    func testConstantTimeEqual() {
        XCTAssertTrue(constantTimeEqual(bytes(32, 1), bytes(32, 1)))
        XCTAssertFalse(constantTimeEqual(bytes(32, 1), bytes(31, 1)))
        var other = bytes(32, 1)
        other[31] = 2
        XCTAssertFalse(constantTimeEqual(bytes(32, 1), other))
    }

    private func assertCode(_ code: String, line: UInt = #line, _ body: () throws -> Any) {
        XCTAssertThrowsError(try body(), line: line) { error in
            XCTAssertEqual((error as? WifiContract.Failure)?.code, code, line: line)
        }
    }
}

final class PeerStoreTests: XCTestCase {
    func testCommitTrustAndMarkConnected() throws {
        let secrets = InMemorySecretStore()
        let defaults = freshDefaults()
        let store = PeerStore(secrets: secrets, defaults: defaults)
        try store.commit(peerID: bytes(16, 1), secret: bytes(32, 2), label: "Tab")
        XCTAssertEqual(store.secret(for: bytes(16, 1)), bytes(32, 2))
        XCTAssertEqual(store.label(for: bytes(16, 1)), "Tab")
        XCTAssertNil(store.tablets.first?.lastConnectedAt)
        store.markConnected(bytes(16, 1))
        // A new process sees the same tablet.
        let reloaded = PeerStore(secrets: secrets, defaults: defaults)
        XCTAssertEqual(reloaded.tablets.count, 1)
        XCTAssertNotNil(reloaded.tablets.first?.lastConnectedAt)
        XCTAssertTrue(reloaded.isTrusted(bytes(16, 1)))
    }

    func testTheListIsFullAt64TabletsUntilOneIsRemoved() throws {
        XCTAssertEqual(PeerStore.maxTablets, 64)
        let secrets = InMemorySecretStore()
        let defaults = freshDefaults()
        let store = PeerStore(secrets: secrets, defaults: defaults)
        for id in 1...64 { try store.commit(peerID: bytes(16, UInt8(id)), secret: bytes(32, 2), label: "Tab") }
        let saved = store.tablets
        XCTAssertThrowsError(try store.commit(peerID: bytes(16, 65), secret: bytes(32, 3), label: "New")) {
            XCTAssertEqual($0 as? PeerStore.CommitError, .full)
        }
        XCTAssertEqual(store.tablets, saved)
        XCTAssertEqual(try secrets.accounts().count, 64, "no secret is left behind")
        // Saved tablets still work, also after a restart, and the limit still holds then.
        let reloaded = PeerStore(secrets: secrets, defaults: defaults)
        XCTAssertEqual(reloaded.tablets.count, 64)
        reloaded.markConnected(bytes(16, 1))
        XCTAssertNotNil(reloaded.tablets.first?.lastConnectedAt)
        XCTAssertThrowsError(try reloaded.commit(peerID: bytes(16, 65), secret: bytes(32, 3), label: "New"))
        // A removed tablet makes room, also for itself.
        reloaded.revoke(bytes(16, 1))
        try reloaded.commit(peerID: bytes(16, 1), secret: bytes(32, 3), label: "Again")
        XCTAssertEqual(reloaded.secret(for: bytes(16, 1)), bytes(32, 3))
        XCTAssertEqual(reloaded.tablets.count, 64)
    }

    func testASavedTabletIsNeverReplacedByAnotherCommit() throws {
        let store = PeerStore(secrets: InMemorySecretStore(), defaults: freshDefaults())
        try store.commit(peerID: bytes(16, 1), secret: bytes(32, 2), label: "Tab")
        let saved = store.tablets
        XCTAssertThrowsError(try store.commit(peerID: bytes(16, 1), secret: bytes(32, 3), label: "Other")) {
            XCTAssertEqual($0 as? PeerStore.CommitError, .alreadyPaired)
        }
        XCTAssertEqual(store.secret(for: bytes(16, 1)), bytes(32, 2))
        XCTAssertEqual(store.tablets, saved)
    }

    func testFailedSecretWriteLeavesNothingTrusted() {
        let secrets = InMemorySecretStore()
        secrets.failWrites = true
        let store = PeerStore(secrets: secrets, defaults: freshDefaults())
        XCTAssertThrowsError(try store.commit(peerID: bytes(16, 1), secret: bytes(32, 2), label: "Tab"))
        XCTAssertFalse(store.isTrusted(bytes(16, 1)))
        XCTAssertTrue(store.tablets.isEmpty)
    }

    /// A crash between the secret write and the metadata write leaves an orphan secret: it is
    /// never trusted and is removed at the next launch.
    func testOrphanSecretsAreNotTrustedAndArePruned() throws {
        let secrets = InMemorySecretStore()
        try secrets.set(bytes(32, 2), account: WifiContract.base64url(bytes(16, 1)))
        let store = PeerStore(secrets: secrets, defaults: freshDefaults())
        XCTAssertFalse(store.isTrusted(bytes(16, 1)))
        XCTAssertEqual(try secrets.accounts(), [])
    }

    func testMetadataWithoutSecretIsNotTrusted() throws {
        let secrets = InMemorySecretStore()
        let defaults = freshDefaults()
        try PeerStore(secrets: secrets, defaults: defaults).commit(peerID: bytes(16, 1), secret: bytes(32, 2), label: "T")
        try secrets.remove(account: WifiContract.base64url(bytes(16, 1)))
        let store = PeerStore(secrets: secrets, defaults: defaults)
        XCTAssertFalse(store.isTrusted(bytes(16, 1)))
        XCTAssertTrue(store.tablets.isEmpty, "a tablet that can never connect is not listed")
    }

    func testRevokeIsImmediateAndNotifies() throws {
        let secrets = InMemorySecretStore()
        let defaults = freshDefaults()
        let store = PeerStore(secrets: secrets, defaults: defaults)
        try store.commit(peerID: bytes(16, 1), secret: bytes(32, 2), label: "A")
        try store.commit(peerID: bytes(16, 3), secret: bytes(32, 4), label: "B")
        var revoked: [Data] = []
        store.onRevoke = { revoked.append($0) }
        store.revoke(bytes(16, 1))
        XCTAssertEqual(revoked, [bytes(16, 1)])
        XCTAssertFalse(store.isTrusted(bytes(16, 1)))
        XCTAssertTrue(store.isTrusted(bytes(16, 3)))
        XCTAssertEqual(try secrets.accounts(), [WifiContract.base64url(bytes(16, 3))])
        XCTAssertFalse(PeerStore(secrets: secrets, defaults: defaults).isTrusted(bytes(16, 1)))
    }
}

final class LocalNetworkPolicyTests: XCTestCase {
    private let policy = LocalNetworkPolicy(interfaces: [
        LocalInterface(name: "en0", address: [192, 168, 1, 10], prefixLength: 24),
        LocalInterface(name: "bridge100", address: [192, 168, 2, 1], prefixLength: 24),
        LocalInterface(name: "en0", address: LocalNetworkPolicy.parse("fd00:1::10")!, prefixLength: 64),
        LocalInterface(name: "en0", address: LocalNetworkPolicy.parse("fe80::1")!, prefixLength: 64),
    ])

    func testOnlyPrivateAddressesOnServedSubnetsAreAllowed() {
        XCTAssertTrue(policy.allows("192.168.1.77"))
        XCTAssertTrue(policy.allows("192.168.2.5"), "Internet Sharing hotspot")
        XCTAssertTrue(policy.allows("::ffff:192.168.1.77"))
        XCTAssertTrue(policy.allows("fd00:1::99"))
        XCTAssertTrue(policy.allows("fe80::abcd%en0"))
        XCTAssertTrue(policy.allows("127.0.0.1"))
        XCTAssertFalse(policy.allows("192.168.3.5"), "another subnet")
        XCTAssertFalse(policy.allows("8.8.8.8"))
        XCTAssertFalse(policy.allows("100.64.0.5"), "CGNAT is not a local network")
        XCTAssertFalse(policy.allows("fd00:2::99"))
        XCTAssertFalse(policy.allows("2001:db8::1"))
        XCTAssertFalse(policy.allows("not an address"))
    }

    func testVpnAndVirtualInterfacesAreNotServed() {
        for name in ["utun3", "ipsec0", "ppp0", "awdl0", "llw0", "vmnet8", "lo0", "anpi1", "gif0"] {
            XCTAssertFalse(LocalNetworkPolicy.isServed(name), name)
        }
        for name in ["en0", "en7", "bridge100"] { XCTAssertTrue(LocalNetworkPolicy.isServed(name), name) }
        let vpn = LocalNetworkPolicy.serving([
            LocalInterface(name: "utun4", address: [10, 8, 0, 2], prefixLength: 24),
            LocalInterface(name: "en0", address: [192, 168, 1, 10], prefixLength: 24),
        ])
        XCTAssertEqual(vpn.interfaces.map(\.name), ["en0"])
        XCTAssertFalse(vpn.allows("10.8.0.9"), "a tablet reached through a VPN")
        XCTAssertTrue(vpn.allows("192.168.1.20"))
    }

    func testEndpointsPreferIPv4AndSkipLinkLocal() {
        XCTAssertEqual(
            policy.endpoints(port: 27184).map(\.description),
            ["192.168.1.10:27184", "192.168.2.1:27184", "[fd00:1::10]:27184"])
    }
}

/// A folder for one test, so nothing touches the user's own key and pairings.
func temporaryPrivateFiles() -> PrivateFiles {
    PrivateFiles(directory: FileManager.default.temporaryDirectory.appending(path: "otter-wifi-\(UUID().uuidString)"))
}

final class PrivateStoresTests: XCTestCase {
    private let files = temporaryPrivateFiles()

    override func tearDown() {
        try? FileManager.default.removeItem(at: files.directory)
        super.tearDown()
    }

    func testIdentityIsStableAcrossLaunchesAndRenewsWithTheSameKey() throws {
        let first = try HostIdentityStore(files: files).loadOrCreate()
        XCTAssertEqual(first.pin.count, 32)
        XCTAssertEqual(try WifiContract.spkiPin(certificateDER: first.certificateDER), first.pin)
        let again = try HostIdentityStore(files: files).loadOrCreate()
        XCTAssertEqual(again.pin, first.pin)
        XCTAssertEqual(again.certificateDER, first.certificateDER, "the certificate is reused, not reissued")

        let later = Date().addingTimeInterval(9.5 * 365 * 86_400)
        let renewed = try HostIdentityStore(files: files).loadOrCreate(now: later)
        XCTAssertNotEqual(renewed.certificateDER, first.certificateDER)
        XCTAssertEqual(renewed.pin, first.pin, "renewal keeps the key, so tablets keep their pin")
    }

    func testResetMakesANewPin() throws {
        let store = HostIdentityStore(files: files)
        let first = try store.loadOrCreate()
        try store.reset()
        XCTAssertNotEqual(try store.loadOrCreate().pin, first.pin)
    }

    func testAnUnreadableKeyIsAnErrorNotANewIdentity() throws {
        try files.write(Data("damaged".utf8), to: "host-key")
        XCTAssertThrowsError(try HostIdentityStore(files: files).loadOrCreate())
        XCTAssertEqual(try files.read("host-key"), Data("damaged".utf8))
    }

    func testFilesAreOnlyForThisUser() throws {
        try FileManager.default.createDirectory(
            at: files.directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o755])
        _ = try HostIdentityStore(files: files).loadOrCreate()
        try FileSecretStore(files: files).set(bytes(32, 1), account: "peer-a")
        func mode(_ path: String) throws -> Int? {
            try FileManager.default.attributesOfItem(atPath: path)[.posixPermissions] as? Int
        }
        XCTAssertEqual(try mode(files.directory.path), 0o700)
        let names = try FileManager.default.contentsOfDirectory(atPath: files.directory.path).sorted()
        XCTAssertEqual(names, ["host-certificate", "host-key", "tablet-secrets"], "no temporary file is left")
        for name in names { XCTAssertEqual(try mode(files.directory.appending(path: name).path), 0o600, name) }
    }

    func testFileSecretStoreRoundTrip() throws {
        let secrets = FileSecretStore(files: files)
        XCTAssertEqual(try secrets.accounts(), [])
        try secrets.set(bytes(32, 1), account: "peer-a")
        try secrets.set(bytes(32, 2), account: "peer-a")
        try secrets.set(bytes(32, 3), account: "peer-b")
        let reopened = FileSecretStore(files: files)
        XCTAssertEqual(try reopened.get(account: "peer-a"), bytes(32, 2))
        XCTAssertEqual(try reopened.accounts().sorted(), ["peer-a", "peer-b"])
        try reopened.remove(account: "peer-a")
        XCTAssertNil(try reopened.get(account: "peer-a"))
        XCTAssertEqual(try reopened.accounts(), ["peer-b"])
    }
}
