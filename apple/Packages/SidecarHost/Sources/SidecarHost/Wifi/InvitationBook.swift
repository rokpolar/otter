import Foundation

/// The pairing transaction for manual `otter-pair:` invitations (docs/WIFI-PROTOCOL.md, host
/// state machine, approval wait). At most one invitation is open at a time.
///
/// - `reserve` ties the invitation to the first valid `pair_request`. The same peer ID and secret
///   asking again (a retry after a dropped connection) gets the same reservation; any other
///   peer gets `busy`. A wrong token gets `invalid_token`; an unknown, expired or used
///   invitation gets `expired_invitation`. A peer ID that is already paired gets `rejected`, so a
///   pairing request can never replace the secret of a saved tablet.
/// - `decide(approve:)` is the user's answer. Approval commits the credential through `commit`
///   and only then reports `.accepted`; a failed commit reports `.rejected` and calls
///   `onCommitFailure`, so the user learns why.
/// - The reservation and the user's answer outlive any one connection, so a tablet that loses
///   the connection while waiting can come back and still be accepted, or recover with
///   `connect_request` after the host has committed.
final class InvitationBook {
    static let lifetime: TimeInterval = 120

    enum Outcome: Equatable {
        case waiting
        case accepted
        case rejected
    }

    /// What the approval prompt shows.
    struct PendingApproval: Equatable {
        let label: String
    }

    struct Open: Equatable {
        let text: String
        let expires: Date
        let pending: PendingApproval?
        let code: String
        var formattedCode: String { code.prefix(3) + " " + code.suffix(3) }
        /// False once a tablet has reserved the invitation: any other tablet would get `busy`.
        var acceptsTablets: Bool { pending == nil }
    }

    private struct Reservation {
        let peerID: Data
        let secret: Data
        let label: String
    }

    private struct Active {
        let invitation: WifiContract.Invitation
        let text: String
        let expires: Date
        var reservation: Reservation?
        let code = String(format: "%06d", Int.random(in: 0..<1_000_000))
        var pinFailures = 0
    }

    private let commit: (_ peerID: Data, _ secret: Data, _ label: String) throws -> Void
    private let isPaired: (_ peerID: Data) -> Bool
    private let lock = NSLock()
    private var active: Active?
    /// Answers for peers whose invitation has closed, for connections still waiting on them.
    private var settled: [Data: Outcome] = [:]
    /// Called after any change the UI shows (new, reserved, settled, expired, cancelled).
    var onChange: (() -> Void)?
    /// Called on the deciding thread when an approved tablet couldn't be saved.
    var onCommitFailure: ((Error) -> Void)?

    init(
        isPaired: @escaping (_ peerID: Data) -> Bool = { _ in false },
        commit: @escaping (_ peerID: Data, _ secret: Data, _ label: String) throws -> Void
    ) {
        self.isPaired = isPaired
        self.commit = commit
    }

    /// Pairs into `peers`, refusing tablets that are already saved there.
    convenience init(peers: PeerStore) {
        self.init(isPaired: { peers.isPaired($0) }) { peerID, secret, label in
            try peers.commit(peerID: peerID, secret: secret, label: label)
        }
    }

    /// Opens a new invitation, replacing (and rejecting) any open one. Returns the `otter-pair:` text.
    func create(pin: Data, endpoints: [WifiContract.Endpoint], label: String, now: Date = Date()) throws -> String {
        let expires = now.addingTimeInterval(Self.lifetime)
        let invitation = WifiContract.Invitation(
            id: Self.random(16), token: Self.random(32), pin: pin, endpoints: endpoints,
            expires: UInt64(expires.timeIntervalSince1970), label: label)
        let text = try WifiContract.encodeInvitation(invitation)
        lock.withLock {
            closeActive(as: .rejected)
            settled = [:]
            active = Active(invitation: invitation, text: text, expires: expires, reservation: nil)
        }
        onChange?()
        return text
    }

    /// The open invitation, or nil once it is used, expired or cancelled (so the UI clears it).
    func current(now: Date = Date()) -> Open? {
        let (open, changed) = lock.withLock { () -> (Open?, Bool) in
            let changed = expireIfNeeded(now: now)
            guard let active else { return (nil, changed) }
            return (
                Open(
                    text: active.text, expires: active.expires,
                    pending: active.reservation.map { PendingApproval(label: $0.label) }, code: active.code), changed
            )
        }
        if changed { onChange?() }
        return open
    }

    /// Cancels the open invitation; a waiting tablet gets `rejected`.
    func cancel() {
        lock.withLock { closeActive(as: .rejected) }
        onChange?()
    }

    /// Bind the challenge to this opening, including across cancellation and replacement.
    func pinInvitation(for peerID: Data) throws -> Data {
        try lock.withLock {
            _ = expireIfNeeded(now: Date())
            guard let active else { throw WifiContract.Failure("closed", code: "expired_invitation") }
            if let pending = active.reservation, pending.peerID != peerID {
                throw WifiContract.Failure("reserved", code: "busy")
            }
            return active.invitation.id
        }
    }

    func reserveWithPin(invitationID: Data, peerID: Data, secret: Data, label: String,
                        sessionID: Data, nonce: Data, mac: Data) throws -> Bool {
        let snapshot = try lock.withLock { () -> Active in
            guard let active, active.invitation.id == invitationID else {
                throw WifiContract.Failure("closed", code: "expired_invitation")
            }
            return active
        }
        // Derive outside the lock. Recheck the opening and reservation before counting or admitting.
        let expected = try WifiContract.pinMAC(code: snapshot.code, pin: snapshot.invitation.pin,
                                               peerID: peerID, sessionID: sessionID, nonce: nonce)
        if !constantTimeEqual(mac, expected) {
            let burned = try lock.withLock { () -> Bool in
                _ = expireIfNeeded(now: Date())
                guard var current = active, current.invitation.id == invitationID else {
                    throw WifiContract.Failure("closed", code: "expired_invitation")
                }
                if let pending = current.reservation, pending.peerID != peerID {
                    throw WifiContract.Failure("reserved", code: "busy")
                }
                current.pinFailures += 1
                active = current
                if current.pinFailures < 5 { return false }
                closeActive(as: .rejected)
                return true
            }
            if burned { onChange?() }
            throw WifiContract.Failure("incorrect code", code: "invalid_token")
        }
        return try reserve(invitationID: invitationID, token: snapshot.invitation.token,
                           peerID: peerID, secret: secret, label: label)
    }

    /// Reserves the invitation for this request. Returns true for a new reservation (show the
    /// prompt) and false for an idempotent repeat. Throws a `WifiContract.Failure` whose `code`
    /// is the wire error.
    @discardableResult
    func reserve(
        invitationID: Data, token: Data, peerID: Data, secret: Data, label: String, now: Date = Date()
    ) throws -> Bool {
        let result: Result<Bool, WifiContract.Failure> = lock.withLock {
            _ = expireIfNeeded(now: now)
            guard var current = active, current.invitation.id == invitationID else {
                return .failure(WifiContract.Failure("unknown invitation", code: "expired_invitation"))
            }
            guard constantTimeEqual(current.invitation.token, token) else {
                return .failure(WifiContract.Failure("token mismatch", code: "invalid_token"))
            }
            if let reserved = current.reservation {
                guard reserved.peerID == peerID, constantTimeEqual(reserved.secret, secret) else {
                    return .failure(WifiContract.Failure("invitation reserved", code: "busy"))
                }
                return .success(false)
            }
            guard !isPaired(peerID) else {
                return .failure(WifiContract.Failure("peer already paired", code: "rejected"))
            }
            current.reservation = Reservation(peerID: peerID, secret: secret, label: label)
            active = current
            return .success(true)
        }
        let isNew = try result.get()
        if isNew { onChange?() }
        return isNew
    }

    /// The user's answer to the pending request. Approval commits before anything is accepted.
    func decide(approve: Bool, now: Date = Date()) {
        let failure = lock.withLock { () -> Error? in
            _ = expireIfNeeded(now: now)
            guard let reservation = active?.reservation else { return nil }
            var outcome = Outcome.rejected
            var failure: Error?
            if approve {
                do {
                    try commit(reservation.peerID, reservation.secret, reservation.label)
                    outcome = .accepted
                } catch {
                    DiagnosticsLog.shared.add("Wi-Fi: couldn't save the pairing: \(error)")
                    failure = error
                }
            }
            closeActive(as: outcome)
            return failure
        }
        if let failure { onCommitFailure?(failure) }
        onChange?()
    }

    /// Where this peer's request stands.
    func outcome(for peerID: Data, now: Date = Date()) -> Outcome {
        let (outcome, changed) = lock.withLock { () -> (Outcome, Bool) in
            let changed = expireIfNeeded(now: now)
            if let reserved = active?.reservation, reserved.peerID == peerID { return (.waiting, changed) }
            return (settled[peerID] ?? .rejected, changed)
        }
        if changed { onChange?() }
        return outcome
    }

    /// When the open invitation expires; waiting beyond it is pointless.
    func expiry(for peerID: Data) -> Date? {
        lock.withLock { active?.reservation?.peerID == peerID ? active?.expires : nil }
    }

    // MARK: - Under `lock`

    private func expireIfNeeded(now: Date) -> Bool {
        guard let active, now >= active.expires else { return false }
        closeActive(as: .rejected)
        return true
    }

    private func closeActive(as outcome: Outcome) {
        if let reserved = active?.reservation { settled[reserved.peerID] = outcome }
        active = nil
    }

    private static func random(_ count: Int) -> Data {
        var generator = SystemRandomNumberGenerator()
        return Data((0..<count).map { _ in UInt8.random(in: 0...255, using: &generator) })
    }
}

/// Compares secrets without stopping at the first difference.
func constantTimeEqual(_ a: Data, _ b: Data) -> Bool {
    guard a.count == b.count else { return false }
    var difference: UInt8 = 0
    for (x, y) in zip(a, b) { difference |= x ^ y }
    return difference == 0
}
