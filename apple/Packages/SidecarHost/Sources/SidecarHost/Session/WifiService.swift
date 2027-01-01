import AppKit
import Combine
import Foundation

/// The Mac's Wi-Fi state for the UI: sharing on/off, the open invitation, a pending approval,
/// paired tablets, USB-assisted pairing and user-action problems. Owns the identity, stores,
/// listener, Bonjour record and UDP discovery responder. Main thread.
final class WifiService: ObservableObject {
    /// USB-assisted pairing of the tablet on the current USB session.
    struct USBPairing: Equatable {
        enum Phase: Equatable {
            case offered
            case waitingForSharing
            case sending
            case stored
            case failed(String)
        }

        let tabletLabel: String
        var phase: Phase
        /// A tablet with this name is already paired (auto-pair skips it).
        var alreadyPaired: Bool
    }

    /// One served address: `#123` and `192.168.1.123:27184`; IPv6 has no shorthand.
    struct AddressRow: Equatable, Identifiable {
        let shorthand: String?
        let full: String
        var id: String { full }

        init(shorthand: String?, full: String) {
            self.shorthand = shorthand
            self.full = full
        }

        init(_ endpoint: WifiContract.Endpoint) {
            let parts = endpoint.host.split(separator: ".")
            shorthand = parts.count == 4 && !endpoint.host.contains(":") ? "#\(parts[3])" : nil
            full = endpoint.description
        }
    }

    @Published private(set) var isSharing = false
    @Published private(set) var port: UInt16 = 0
    @Published private(set) var invitation: InvitationBook.Open?
    @Published private(set) var tablets: [PairedTablet] = []
    @Published private(set) var problem: String?
    @Published private(set) var activePeer: Data?
    @Published private(set) var usbPairing: USBPairing?
    /// The open invitation as a QR code; nil once it is consumed, cancelled or expired.
    @Published private(set) var invitationQR: CGImage?
    private var invitationQRText: String?

    private let identityStore: HostIdentityStore
    private let peers: PeerStore
    private let listenerConfiguration: WifiListener.Configuration
    private let discoveryConfiguration: DiscoveryResponder.Configuration
    private(set) lazy var invitations: InvitationBook = {
        let book = InvitationBook(peers: peers)
        book.onChange = { [weak self] in DispatchQueue.main.async { self?.refresh() } }
        book.onCommitFailure = { [weak self] error in
            DispatchQueue.main.async { self?.problem = Self.describeUnsaved(error) }
        }
        return book
    }()
    private(set) var listener: WifiListener? {
        didSet { listenerLock.withLock { sharedListener = listener } }
    }
    private let listenerLock = NSLock()
    private var sharedListener: WifiListener?
    private var responder: DiscoveryResponder?
    private var advertisedPairing: Bool?
    private var provisioner: USBProvisioner?
    private var wantsUSBProvision = false
    private var provisionTimer: Timer?
    /// Loaded off the main thread when sharing starts (it reads and may create files).
    private var identity: HostIdentity?
    private var ticker: Timer?
    private let work = DispatchQueue(label: "com.rokpolar.otter.wifi.service")
    /// Called on the main thread when the listener appears or disappears, so the session restarts.
    var onListenerChange: (() -> Void)?
    /// Called on the main thread when sharing couldn't start, so the saved switch turns off.
    var onSharingFailed: (() -> Void)?
    private var generation = 0

    /// The running listener, for session threads.
    var currentListener: WifiListener? { listenerLock.withLock { sharedListener } }

    init(
        identityStore: HostIdentityStore = HostIdentityStore(),
        secrets: SecretStore = FileSecretStore(),
        defaults: UserDefaults = .standard,
        listenerConfiguration: WifiListener.Configuration = WifiListener.Configuration(),
        discoveryConfiguration: DiscoveryResponder.Configuration = DiscoveryResponder.Configuration()
    ) {
        self.identityStore = identityStore
        self.listenerConfiguration = listenerConfiguration
        self.discoveryConfiguration = discoveryConfiguration
        peers = PeerStore(secrets: secrets, defaults: defaults)
        peers.onRevoke = { [weak self] peerID in self?.listener?.revoke(peerID) }
        tablets = peers.tablets
    }

    /// Starts or stops listening. Loading the identity reads and may create files, so it runs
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
                let listener = WifiListener(
                    identity: identity, peers: self.peers, invitations: self.invitations,
                    configuration: self.listenerConfiguration)
                let port = try listener.start()
                DispatchQueue.main.async {
                    guard self.isSharing, self.generation == generation else { return listener.stop() }
                    self.listener = listener
                    self.identity = identity
                    self.port = port
                    self.startDiscovery(listener: listener, identity: identity)
                    self.startTicker()
                    self.onListenerChange?()
                    self.provisionIfRequested()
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
        responder?.stop()
        responder = nil
        advertisedPairing = nil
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

    func copyInvitation() {
        guard let text = invitation?.text else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }

    /// The served addresses, IPv4 first with its `#<last-octet>` shorthand.
    var addresses: [AddressRow] {
        guard isSharing, port != 0 else { return [] }
        return LocalNetworkPolicy.current().endpoints(port: port).map(AddressRow.init)
    }

    /// Runs every second. A published property redraws every open window even when it is set to
    /// the value it already has, so only real changes are stored.
    func refresh() {
        update(\.invitation, invitations.current())
        let qrText = invitation?.pending == nil ? invitation?.text : nil
        if qrText != invitationQRText {
            // A copied code that can no longer be used leaves the clipboard too.
            if let old = invitationQRText, invitation?.text != old,
                NSPasteboard.general.string(forType: .string) == old
            {
                NSPasteboard.general.clearContents()
            }
            invitationQRText = qrText
            invitationQR = qrText.flatMap(PairingQRCode.image)
        }
        update(\.tablets, peers.tablets)
        update(\.activePeer, listener?.activePeer)
        if var pairing = usbPairing {
            pairing.alreadyPaired = tablets.contains { $0.label == pairing.tabletLabel }
            update(\.usbPairing, pairing)
        }
        if tablets.count < PeerStore.maxTablets { clearTabletLimitProblem() }
        updateAdvert()
    }

    /// There is room again, so the tablet on the cable can be offered pairing once more.
    private func clearTabletLimitProblem() {
        if problem == Self.tabletLimitProblem { problem = nil }
        guard var pairing = usbPairing, pairing.phase == .failed(Self.tabletLimitProblem) else { return }
        pairing.phase = .offered
        usbPairing = pairing
    }

    private func update<Value: Equatable>(_ property: ReferenceWritableKeyPath<WifiService, Value>, _ value: Value) {
        if self[keyPath: property] != value { self[keyPath: property] = value }
    }

    // MARK: - Discovery

    private func advert(port: UInt16, identity: HostIdentity, pairingOpen: Bool) -> DiscoveryResponder.Advert {
        DiscoveryResponder.Advert(
            tcpPort: port, hostHint: identity.pin.prefix(8), label: Self.hostLabel,
            pairingOpen: pairingOpen)
    }

    /// Bonjour and the UDP responder start with the listener. A responder that can't bind the
    /// discovery port (another Otter host) only costs Tier 2 discovery; it is logged, not shown.
    private func startDiscovery(listener: WifiListener, identity: HostIdentity) {
        let current = advert(
            port: listener.port, identity: identity, pairingOpen: invitations.current()?.acceptsTablets == true)
        listener.advertise(label: current.label, pairingOpen: current.pairingOpen)
        advertisedPairing = current.pairingOpen
        let responder = DiscoveryResponder(advert: current, configuration: discoveryConfiguration)
        do {
            try responder.start()
            self.responder = responder
        } catch {
            DiagnosticsLog.shared.add("Wi-Fi discovery: UDP responder unavailable: \(error)")
        }
    }

    /// Advertises again after this Mac's network interfaces changed: a new UDP responder joins the
    /// multicast group on the current interfaces and the Bonjour record is published again. The
    /// TCP listener and the active session are left alone. Does nothing while not listening.
    func refreshDiscovery() {
        guard let listener, let identity, port != 0 else { return }
        responder?.stop()
        responder = nil
        startDiscovery(listener: listener, identity: identity)
        // `addresses` is computed from the interfaces, so views must be told to read it again.
        objectWillChange.send()
        refresh()
    }

    /// This Mac's end of the active session's connection; nil without a session.
    var activeSessionLocalEndpoint: ActiveLocalEndpoint? { listener?.activeLocalEndpoint }

    /// Re-advertises when an invitation opens, is reserved or closes: `pair=1` and flag bit 0 say
    /// that a tablet can pair now, which is not so while another one waits for approval.
    private func updateAdvert() {
        let pairingOpen = invitation?.acceptsTablets == true
        guard let listener, let identity, port != 0, pairingOpen != advertisedPairing else { return }
        let current = advert(port: port, identity: identity, pairingOpen: pairingOpen)
        advertisedPairing = current.pairingOpen
        listener.advertise(label: current.label, pairingOpen: current.pairingOpen)
        responder?.update(current)
    }

    // MARK: - USB-assisted pairing

    /// A tablet on the USB session offered Wi-Fi pairing. Returns its label, or nil for a
    /// malformed offer. `send` queues a packet on that USB session.
    @discardableResult
    func usbOffered(body: Data, send: @escaping (PacketType, Data) -> Void) -> String? {
        let provisioner = USBProvisioner(
            commit: { [peers] peerID, secret, label in try peers.commit(peerID: peerID, secret: secret, label: label) },
            send: { send(.wifiProvision, $0) })
        guard provisioner.receiveOffer(body), let label = provisioner.tabletLabel else { return nil }
        self.provisioner = provisioner
        wantsUSBProvision = false
        usbPairing = USBPairing(
            tabletLabel: label, phase: .offered, alreadyPaired: tablets.contains { $0.label == label })
        return label
    }

    /// Gives the USB tablet a Wi-Fi credential once the listener is up. The caller has turned
    /// sharing on, by the user's click or because auto-pair was chosen while sharing is on.
    func requestUSBProvision() {
        guard provisioner != nil, usbPairing?.phase != .sending else { return }
        wantsUSBProvision = true
        provisionIfRequested()
    }

    private func provisionIfRequested() {
        guard wantsUSBProvision, let provisioner, var pairing = usbPairing else { return }
        guard let listener, let identity, port != 0 else {
            pairing.phase = .waitingForSharing
            usbPairing = pairing
            return
        }
        wantsUSBProvision = false
        let endpoints = LocalNetworkPolicy.current().endpoints(port: listener.port)
        guard !endpoints.isEmpty else {
            pairing.phase = .failed(
                L("This Mac has no local network address. Connect it to Wi-Fi or Ethernet, or turn on Internet Sharing."))
            usbPairing = pairing
            return
        }
        guard provisioner.provision(pin: identity.pin, hostLabel: Self.hostLabel, endpoints: endpoints) else { return }
        pairing.phase = .sending
        usbPairing = pairing
        provisionTimer?.invalidate()
        provisionTimer = Timer.scheduledTimer(withTimeInterval: USBProvisioner.commitWindow + 0.5, repeats: false) {
            [weak self] _ in
            guard let self, self.provisioner?.expire() == true else { return }
            self.show(self.provisioner?.outcome)
        }
    }

    /// The tablet's `WIFI_PROVISION_RESULT`.
    func usbResult(_ body: Data) {
        guard let outcome = provisioner?.receiveResult(body) else { return }
        provisionTimer?.invalidate()
        if case .stored(let label) = outcome { DiagnosticsLog.shared.add("Wi-Fi: paired \(label) over USB") }
        show(outcome)
        refresh()
    }

    /// The USB session that offered ended; an unanswered credential is discarded.
    func usbEnded() {
        provisioner = nil
        wantsUSBProvision = false
        provisionTimer?.invalidate()
        provisionTimer = nil
        if case .stored = usbPairing?.phase {} else { usbPairing = nil }
        if usbPairing != nil {
            // Keep the "can now connect" note briefly after unplugging, then clear it.
            DispatchQueue.main.asyncAfter(deadline: .now() + 10) { [weak self] in
                if self?.provisioner == nil { self?.usbPairing = nil }
            }
        }
    }

    private func show(_ outcome: USBProvisioner.Outcome?) {
        guard var pairing = usbPairing, let outcome else { return }
        switch outcome {
        case .stored: pairing.phase = .stored
        case .declined: pairing.phase = .failed(L("The tablet didn't accept the Wi-Fi pairing."))
        case .storageUnavailable:
            pairing.phase = .failed(L("The tablet couldn't save the Wi-Fi pairing. Try again, or pair with a code."))
        case .timedOut: pairing.phase = .failed(L("The tablet didn't answer. Try again."))
        case .hostStoreFailed: pairing.phase = .failed(Self.describeUnsaved(nil))
        case .hostStoreFull: pairing.phase = .failed(Self.tabletLimitProblem)
        }
        usbPairing = pairing
    }

    /// Translates the problems kept as text after a language change.
    func retranslate(_ translate: (String) -> String) {
        problem = problem.map(translate)
        if case .failed(let reason) = usbPairing?.phase { usbPairing?.phase = .failed(translate(reason)) }
    }

    private func startTicker() {
        ticker?.invalidate()
        ticker = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in self?.refresh() }
        ticker?.tolerance = 0.2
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

    static var tabletLimitProblem: String {
        String(
            format: L("This Mac can save up to %@ tablets. Remove one you no longer use, then pair again."),
            "\(PeerStore.maxTablets)")
    }

    /// Why an approved tablet wasn't saved.
    static func describeUnsaved(_ error: Error?) -> String {
        if case PeerStore.CommitError.full? = error { return tabletLimitProblem }
        return L("Couldn't save the tablet's Wi-Fi key. Try again.")
    }

    static func describe(_ error: Error) -> String {
        let nsError = error as NSError
        if [NSCocoaErrorDomain, NSOSStatusErrorDomain].contains(nsError.domain) {
            return L("Couldn't read or save this Mac's Wi-Fi key. Check that the disk has free space, then turn on Wi-Fi sharing again.")
        }
        return error.localizedDescription
    }
}
