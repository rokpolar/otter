import AppKit
import Combine
import Foundation

/// The Mac's Wi-Fi state for the UI: sharing on/off, the open invitation, a pending approval,
/// paired tablets and user-action problems. Owns the identity, stores and listener. Main thread.
final class WifiService: ObservableObject {
    @Published private(set) var isSharing = false
    @Published private(set) var port: UInt16 = 0
    @Published private(set) var invitation: InvitationBook.Open?
    @Published private(set) var tablets: [PairedTablet] = []
    @Published private(set) var problem: String?
    @Published private(set) var activePeer: Data?

    private let identityStore: HostIdentityStore
    private let peers: PeerStore
    private lazy var invitations: InvitationBook = {
        let book = InvitationBook { [peers] peerID, secret, label in
            try peers.commit(peerID: peerID, secret: secret, label: label)
        }
        book.onChange = { [weak self] in DispatchQueue.main.async { self?.refresh() } }
        return book
    }()
    private(set) var listener: WifiListener?
    /// Loaded off the main thread when sharing starts (it may need a keychain prompt).
    private var identity: HostIdentity?
    private var ticker: Timer?
    private let work = DispatchQueue(label: "com.rokpolar.otter.wifi.service")
    /// Called on the main thread when the listener appears or disappears, so the session restarts.
    var onListenerChange: (() -> Void)?
    /// Called on the main thread when sharing couldn't start, so the saved switch turns off.
    var onSharingFailed: (() -> Void)?
    private var generation = 0

    init(
        identityStore: HostIdentityStore = HostIdentityStore(),
        secrets: SecretStore = KeychainSecretStore(),
        defaults: UserDefaults = .standard
    ) {
        self.identityStore = identityStore
        peers = PeerStore(secrets: secrets, defaults: defaults)
        peers.onRevoke = { [weak self] peerID in self?.listener?.revoke(peerID) }
        tablets = peers.tablets
    }

    /// Starts or stops listening. Loading the identity may show a keychain prompt, so it runs
    /// off the main thread; failures become `problem`, a user-action state.
    func setSharing(_ on: Bool) {
        guard on != isSharing else { return }
        if !on {
            stopListening()
            return
        }
        isSharing = true
        problem = nil
        generation += 1
        let generation = generation
        work.async { [weak self] in
            guard let self else { return }
            do {
                let identity = try self.identityStore.loadOrCreate()
                let listener = WifiListener(identity: identity, peers: self.peers, invitations: self.invitations)
                let port = try listener.start()
                DispatchQueue.main.async {
                    guard self.isSharing, self.generation == generation else { return listener.stop() }
                    self.listener = listener
                    self.identity = identity
                    self.port = port
                    self.startTicker()
                    self.onListenerChange?()
                }
            } catch {
                DiagnosticsLog.shared.add("Wi-Fi: sharing failed: \(error)")
                DispatchQueue.main.async {
                    guard self.generation == generation else { return }
                    self.isSharing = false
                    self.problem = Self.describe(error)
                    self.onSharingFailed?()
                }
            }
        }
    }

    private func stopListening() {
        isSharing = false
        generation += 1
        invitations.cancel()
        listener?.stop()
        listener = nil
        identity = nil
        port = 0
        ticker?.invalidate()
        ticker = nil
        refresh()
        onListenerChange?()
    }

    /// Opens a two-minute invitation and returns its `otter-pair:` text.
    @discardableResult
    func createInvitation() -> String? {
        guard let listener, let identity else { return nil }
        let endpoints = LocalNetworkPolicy.current().endpoints(port: listener.port)
        guard !endpoints.isEmpty else {
            problem = L("This Mac has no local network address. Connect it to Wi-Fi or Ethernet, or turn on Internet Sharing.")
            return nil
        }
        do {
            let text = try invitations.create(pin: identity.pin, endpoints: endpoints, label: Self.hostLabel)
            problem = nil
            refresh()
            return text
        } catch {
            problem = Self.describe(error)
            return nil
        }
    }

    func cancelInvitation() {
        invitations.cancel()
        refresh()
    }

    /// The user's answer to the pending pairing request.
    func decide(approve: Bool) {
        let book = invitations
        work.async { book.decide(approve: approve) }
    }

    func revoke(_ tablet: PairedTablet) {
        guard let peerID = try? WifiContract.decodeBase64url(tablet.id, size: 16) else { return }
        peers.revoke(peerID)
        refresh()
    }

    func disconnectActive() {
        listener?.disconnectActive()
        refresh()
    }

    func copyInvitation() {
        guard let text = invitation?.text else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }

    /// The address lines shown under the invitation, e.g. "192.168.1.123:27184".
    var addresses: [String] {
        guard isSharing, port != 0 else { return [] }
        return LocalNetworkPolicy.current().endpoints(port: port).map(\.description)
    }

    func refresh() {
        invitation = invitations.current()
        tablets = peers.tablets
        activePeer = listener?.activePeer
    }

    private func startTicker() {
        ticker?.invalidate()
        ticker = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in self?.refresh() }
    }

    static var hostLabel: String {
        let name = Host.current().localizedName ?? "Mac"
        var label = ""
        for character in name where !(character.unicodeScalars.first.map(CharacterSet.controlCharacters.contains) ?? false) {
            guard (label + String(character)).utf8.count <= WifiContract.maxLabelBytes else { break }
            label.append(character)
        }
        return label.isEmpty ? "Mac" : label
    }

    static func describe(_ error: Error) -> String {
        let nsError = error as NSError
        if nsError.domain == NSOSStatusErrorDomain {
            return L("Couldn't use this Mac's Wi-Fi key in the keychain. Allow Otter when macOS asks, then turn on Wi-Fi sharing again.")
        }
        return error.localizedDescription
    }
}
