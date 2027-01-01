import Foundation

/// The host side of USB-assisted Wi-Fi pairing (docs/WIFI-PROTOCOL.md, packets 0x15–0x17) for
/// one USB session.
///
/// - The tablet offers once (`WIFI_OFFER`) after seeing CAPS bit 5. Nothing is sent until the
///   user acts: the **Enable Wi-Fi for this tablet** button, or the opt-in auto-pair setting
///   while Wi-Fi sharing is on. The owner enforces that; this type only refuses to provision
///   without an offer.
/// - `provision` makes a fresh peer ID and secret and keeps them in memory only. They reach the
///   peer store (the same one QR pairing uses, so revocation is identical) only when the tablet
///   answers "stored" for the same peer ID within `commitWindow`. Anything else is discarded.
/// - Malformed or unexpected bodies are ignored; the USB session goes on.
///
/// Not thread-safe: `WifiService` calls it on the main thread.
final class USBProvisioner {
    typealias W = WifiContract

    enum Outcome: Equatable {
        case stored(label: String)
        case declined
        case storageUnavailable
        case timedOut
        case hostStoreFailed
        /// This Mac already has `PeerStore.maxTablets` saved.
        case hostStoreFull
    }

    static let commitWindow: TimeInterval = 30

    /// The tablet's name from its offer; nil until a valid offer arrives.
    private(set) var tabletLabel: String?
    private(set) var outcome: Outcome?
    private var pending: (peerID: Data, secret: Data, deadline: Date)?

    private let commit: (_ peerID: Data, _ secret: Data, _ label: String) throws -> Void
    private let send: (Data) -> Void
    private let now: () -> Date
    private let random: (Int) -> Data

    init(
        commit: @escaping (_ peerID: Data, _ secret: Data, _ label: String) throws -> Void,
        send: @escaping (Data) -> Void,
        now: @escaping () -> Date = Date.init,
        random: @escaping (Int) -> Data = WifiListener.random
    ) {
        self.commit = commit
        self.send = send
        self.now = now
        self.random = random
    }

    var isWaitingForTablet: Bool { pending != nil }

    /// Accepts the first well-formed offer of the session. Returns true when it was accepted.
    @discardableResult
    func receiveOffer(_ body: Data) -> Bool {
        guard tabletLabel == nil, let label = W.parseWifiOffer(body) else { return false }
        tabletLabel = label
        return true
    }

    /// Sends `WIFI_PROVISION` with a new credential. Returns false without an offer, while a
    /// previous provision is still waiting, or when the fields don't fit the packet.
    @discardableResult
    func provision(pin: Data, hostLabel: String, endpoints: [W.Endpoint]) -> Bool {
        expire()
        guard tabletLabel != nil, pending == nil else { return false }
        let peerID = random(16)
        let secret = random(32)
        let provision = W.Provision(
            pin: pin, peerID: peerID, secret: secret, label: hostLabel,
            endpoints: Array(endpoints.prefix(W.maxEndpoints)))
        guard let body = try? W.serialize(provision) else { return false }
        pending = (peerID, secret, now().addingTimeInterval(Self.commitWindow))
        outcome = nil
        send(body)
        return true
    }

    /// Handles `WIFI_PROVISION_RESULT`. Returns the outcome when this result settled the
    /// pending provision, nil when the body was ignored.
    @discardableResult
    func receiveResult(_ body: Data) -> Outcome? {
        expire()
        guard let result = W.parseWifiProvisionResult(body), let current = pending,
            result.peerID == current.peerID, let label = tabletLabel
        else { return nil }
        pending = nil
        switch result.status {
        case .stored:
            do {
                try commit(current.peerID, current.secret, label)
                outcome = .stored(label: label)
            } catch PeerStore.CommitError.full {
                outcome = .hostStoreFull
            } catch {
                outcome = .hostStoreFailed
            }
        case .declined:
            outcome = .declined
        case .storageUnavailable:
            outcome = .storageUnavailable
        }
        return outcome
    }

    /// Discards a provision whose window has passed. Returns true when it did.
    @discardableResult
    func expire() -> Bool {
        guard let current = pending, now() >= current.deadline else { return false }
        pending = nil
        outcome = .timedOut
        return true
    }
}
