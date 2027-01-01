import Foundation
import Network
import Security

/// Counts events per key over the last minute. Asking about a key never stores it, and recording
/// drops every expired key, so peers can't grow the table by inventing addresses or IDs.
struct RecentEvents<Key: Hashable> {
    static var window: TimeInterval { 60 }
    private var times: [Key: [Date]] = [:]

    var keyCount: Int { times.count }

    func count(_ key: Key, now: Date) -> Int { times[key]?.filter { Self.isRecent($0, now) }.count ?? 0 }

    mutating func record(_ key: Key, now: Date) {
        times = times.compactMapValues { dates in
            let recent = dates.filter { Self.isRecent($0, now) }
            return recent.isEmpty ? nil : recent
        }
        times[key, default: []].append(now)
    }

    private static func isRecent(_ date: Date, _ now: Date) -> Bool { now.timeIntervalSince(date) < window }
}

/// This Mac's end of a connection. Two interfaces can have the same address (`fe80::1` above all),
/// so the interface's name belongs to it; nil when the system didn't say.
struct ActiveLocalEndpoint: Equatable {
    /// The bytes `LocalInterface.address` uses: 4 or 16, IPv4-mapped unwrapped, no zone.
    let address: Data
    let interfaceName: String?

    /// True when the interface this end is on still has the address in `next`. With an unknown name,
    /// one and the same interface must be the address's only owner in `previous` and `next`; with
    /// none or several, or a link-local address, there is no telling, so the answer is false.
    func isServed(by next: [LocalInterface], previous: [LocalInterface]) -> Bool {
        func owners(_ interfaces: [LocalInterface]) -> [String] {
            interfaces.filter { Data($0.address) == address }.map(\.name)
        }
        if let interfaceName { return owners(next).contains(interfaceName) }
        let before = owners(previous)
        return !LocalNetworkPolicy.isLinkLocal([UInt8](address)) && before.count == 1 && owners(next) == before
    }
}

/// The Mac's Wi-Fi endpoint: a TLS 1.3 `NWListener` and the host state machine of
/// docs/WIFI-PROTOCOL.md (preface → pair_request/connect_request → challenge/proof →
/// session_ready), feeding authenticated streams to one `StreamSession` at a time.
///
/// - Listens only while enabled, on the preferred port 27184 or any free port if that is taken.
///   Tablets must connect from a private address on a served interface (`LocalNetworkPolicy`).
/// - Every handshake runs on its own thread with deadlines; at most `maxPendingHandshakes`
///   at once and `maxPendingPerAddress` per address.
/// - The single stream slot is granted only after the proof checks out, trust and sharing are
///   confirmed again, and a session is waiting for a tablet. Any other authenticated tablet gets
///   `busy` and never preempts the one streaming. A tablet that already sent something after its
///   proof, before `session_ready`, gets `protocol_error`.
/// - Nothing about tokens, secrets or proofs is logged.
final class WifiListener {
    typealias W = WifiContract

    struct Configuration {
        var preferredPort: UInt16 = W.preferredTCPPort
        /// Tests bind 127.0.0.1 only.
        var loopbackOnly = false
        var stageTimeout: TimeInterval = 10
        var writeTimeout: TimeInterval = 2
        var maxPendingHandshakes = 8
        var maxPendingPerAddress = 2
        var maxProofFailuresPerPeerPerMinute = 5
        var maxAttemptsPerAddressPerMinute = 20
        /// `retry_after_ms` when another tablet holds the slot or no session is waiting.
        var busyRetryMillis: UInt64 = 3000
        var rateLimitRetryMillis: UInt64 = 60_000
    }

    /// An authenticated tablet's stream, owned by the slot until `release`.
    struct Session {
        let peerID: Data
        let label: String
        let stream: NetworkByteStream
        /// This Mac's end of the connection, fixed when the session is made.
        let localEndpoint: ActiveLocalEndpoint?
        fileprivate let token: UUID
    }

    enum ListenerError: Error, LocalizedError {
        case unavailable(String)

        var errorDescription: String? {
            switch self {
            case .unavailable(let reason):
                return String(format: L("Couldn't start Wi-Fi sharing: %@"), reason)
            }
        }
    }

    private let identity: HostIdentity
    private let peers: PeerStore
    private let invitations: InvitationBook
    private let configuration: Configuration
    private let policy: () -> LocalNetworkPolicy
    private let queue = DispatchQueue(label: "com.rokpolar.otter.wifi.listener")

    private let condition = NSCondition()
    // Guarded by `condition`.
    private var listener: NWListener?
    private var enabled = false
    private var handshakes: [UUID: (stream: NetworkByteStream, address: String, peerID: Data?)] = [:]
    private var attempts = RecentEvents<String>()
    private var proofFailures = RecentEvents<Data>()
    private var waitingConsumers = 0
    private var slot: (session: Session, handedOff: Bool)?
    private(set) var port: UInt16 = 0

    /// One line per noteworthy event, for diagnostics. Never contains secrets.
    var log: (String) -> Void = { DiagnosticsLog.shared.add("Wi-Fi: \($0)") }

    init(
        identity: HostIdentity, peers: PeerStore, invitations: InvitationBook,
        configuration: Configuration = Configuration(),
        policy: @escaping () -> LocalNetworkPolicy = LocalNetworkPolicy.current
    ) {
        self.identity = identity
        self.peers = peers
        self.invitations = invitations
        self.configuration = configuration
        self.policy = policy
    }

    var isEnabled: Bool { condition.withLock { enabled } }

    // MARK: - Lifecycle

    /// Starts listening; returns the port. The preferred port falls back to any free one.
    @discardableResult
    func start() throws -> UInt16 {
        condition.withLock { enabled = true }
        do {
            let started = try open(port: configuration.preferredPort)
            return started
        } catch where configuration.preferredPort != 0 {
            log("port \(configuration.preferredPort) unavailable, using a free port")
            return try open(port: 0)
        }
    }

    /// Stops listening and ends every handshake and the active session.
    func stop() {
        let (active, streams) = condition.withLock { () -> (NWListener?, [NetworkByteStream]) in
            enabled = false
            let active = listener
            listener = nil
            port = 0
            var streams = handshakes.values.map(\.stream)
            if let current = slot?.session.stream { streams.append(current) }
            slot = nil
            condition.broadcast()
            return (active, streams)
        }
        active?.cancel()
        streams.forEach { $0.close() }
    }

    /// Closes the active session and any handshake of a revoked tablet.
    func revoke(_ peerID: Data) {
        let streams = condition.withLock { () -> [NetworkByteStream] in
            var streams = handshakes.values.filter { $0.peerID == peerID }.map(\.stream)
            if let current = slot, current.session.peerID == peerID {
                streams.append(current.session.stream)
                slot = nil
                condition.broadcast()
            }
            return streams
        }
        streams.forEach { $0.close() }
    }

    var activePeer: Data? { condition.withLock { slot?.session.peerID } }

    /// This Mac's end of the active session's connection. Nil without a session.
    var activeLocalEndpoint: ActiveLocalEndpoint? { condition.withLock { slot?.session.localEndpoint } }

    // MARK: - Bonjour

    static let serviceType = "_otter._tcp"

    /// Publishes or updates the `_otter._tcp` record: instance name `label`, TXT `v`, `pair` and
    /// `hint` (first 8 pin bytes, hex) only. Like UDP discovery it is a hint; the tablet checks
    /// the pin. Loopback-only listeners (tests) never advertise.
    func advertise(label: String, pairingOpen: Bool) {
        guard !configuration.loopbackOnly else { return }
        let txt = NWTXTRecord([
            "v": "\(W.networkVersion)",
            "pair": pairingOpen ? "1" : "0",
            "hint": identity.pin.prefix(8).map { String(format: "%02x", $0) }.joined(),
        ])
        let service = NWListener.Service(name: label, type: Self.serviceType, domain: nil, txtRecord: txt)
        queue.async { [weak self] in
            guard let self, let listener = self.condition.withLock({ self.listener }) else { return }
            listener.service = service
        }
    }

    // MARK: - Slot (consumer side)

    /// Waits for the next authenticated tablet. While a consumer waits, the slot can be granted.
    func nextSession(isCancelled: () -> Bool) throws -> Session {
        condition.lock()
        waitingConsumers += 1
        defer {
            waitingConsumers -= 1
            condition.unlock()
        }
        while true {
            if var current = slot, !current.handedOff {
                current.handedOff = true
                slot = current
                return current.session
            }
            condition.unlock()
            let cancelled = isCancelled()
            condition.lock()
            if cancelled { throw CancellationError() }
            _ = condition.wait(until: Date(timeIntervalSinceNow: 0.1))
        }
    }

    /// Frees the slot and closes the session's stream.
    func release(_ session: Session) {
        condition.withLock {
            if slot?.session.token == session.token {
                slot = nil
                condition.broadcast()
            }
        }
        session.stream.close()
    }

    // MARK: - Listening

    private func open(port requested: UInt16) throws -> UInt16 {
        let tls = NWProtocolTLS.Options()
        let options = tls.securityProtocolOptions
        guard let local = sec_identity_create(identity.identity) else {
            throw ListenerError.unavailable("identity")
        }
        sec_protocol_options_set_local_identity(options, local)
        sec_protocol_options_set_min_tls_protocol_version(options, .TLSv13)
        sec_protocol_options_set_max_tls_protocol_version(options, .TLSv13)
        // No tickets, no resumption, so no 0-RTT: every connection authenticates in full.
        sec_protocol_options_set_tls_tickets_enabled(options, false)
        sec_protocol_options_set_tls_resumption_enabled(options, false)
        let tcp = NWProtocolTCP.Options()
        tcp.noDelay = true
        let parameters = NWParameters(tls: tls, tcp: tcp)
        parameters.prohibitedInterfaceTypes = [.cellular]
        let port = NWEndpoint.Port(rawValue: requested) ?? .any
        let listener: NWListener
        if configuration.loopbackOnly {
            parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: port)
            listener = try NWListener(using: parameters)
        } else {
            listener = try NWListener(using: parameters, on: port)
        }
        let ready = DispatchSemaphore(value: 0)
        var failure: NWError?
        listener.stateUpdateHandler = { state in
            switch state {
            case .ready: ready.signal()
            case .failed(let error), .waiting(let error):
                failure = error
                ready.signal()
            default: break
            }
        }
        listener.newConnectionHandler = { [weak self] connection in self?.accept(connection) }
        listener.start(queue: queue)
        guard ready.wait(timeout: .now() + 5) == .success, failure == nil, let actual = listener.port?.rawValue else {
            listener.cancel()
            throw ListenerError.unavailable(failure.map { "\($0)" } ?? "timeout")
        }
        listener.stateUpdateHandler = { [weak self] state in
            if case .failed(let error) = state { self?.log("listener failed: \(error)") }
        }
        let stillEnabled = condition.withLock { () -> Bool in
            guard enabled else { return false }
            self.listener?.cancel()
            self.listener = listener
            self.port = actual
            return true
        }
        guard stillEnabled else {
            listener.cancel()
            throw CancellationError()
        }
        log("listening on port \(actual)")
        return actual
    }

    private func accept(_ connection: NWConnection) {
        guard let address = Self.address(of: connection.endpoint), policy().allows(address) else {
            log("refused a connection from outside the local network")
            connection.cancel()
            return
        }
        let id = UUID()
        let stream = NetworkByteStream(connection: connection)
        let admitted = condition.withLock { () -> Bool in
            let now = Date()
            guard enabled, handshakes.count < configuration.maxPendingHandshakes,
                handshakes.values.filter({ $0.address == address }).count < configuration.maxPendingPerAddress,
                attempts.count(address, now: now) < configuration.maxAttemptsPerAddressPerMinute
            else { return false }
            // Refused connections don't count, or a tablet that keeps retrying would stay locked out.
            attempts.record(address, now: now)
            handshakes[id] = (stream, address, nil)
            return true
        }
        guard admitted else {
            log("refused a connection: too many attempts")
            connection.cancel()
            return
        }
        Thread.detachNewThread { [weak self] in
            guard let self else { return stream.close() }
            self.handshake(id: id, stream: stream)
        }
    }

    // MARK: - Handshake (one thread per connection)

    private var stopped: () -> Bool { { [weak self] in !(self?.isEnabled ?? false) } }

    private func deadline() -> TimeInterval { ProcessInfo.processInfo.systemUptime + configuration.stageTimeout }

    private func handshake(id: UUID, stream: NetworkByteStream) {
        var handedOff = false
        defer {
            condition.withLock { _ = handshakes.removeValue(forKey: id) }
            if !handedOff { stream.close() }
        }
        do {
            stream.start()
            try stream.waitUntilReady(deadline: deadline(), isCancelled: stopped)
            // So that `connect` notices whatever arrived behind the proof.
            stream.readsAhead = true
            try stream.writeAll(W.preface(features: W.knownFeatures), progressTimeout: configuration.writeTimeout)
            try stream.drain(progressTimeout: configuration.writeTimeout)
            do {
                stream.features = try W.parsePreface(
                    stream.readExact(count: W.prefaceSize, deadline: deadline(), isCancelled: stopped)).features
            } catch let failure as W.Failure where failure.code == "not_otter" {
                return  // not an Otter tablet: say nothing more
            }
            var request = try receive(stream)
            if request.type == "pair_request" || request.type == "pin_pair_start" {
                guard try pair(request.object, id: id, stream: stream) else { return }
                request = try receive(stream)
            }
            guard request.type == "connect_request" else { throw W.Failure("unexpected \(request.type)") }
            handedOff = try connect(request.object, id: id, stream: stream)
        } catch let failure as W.Failure {
            send(failure, to: stream)
        } catch {
            // Closed, timed out, or stopped: nothing to tell the tablet.
        }
    }

    private func receive(_ stream: NetworkByteStream) throws -> (type: String, object: W.Object) {
        let header = try stream.readExact(count: 4, deadline: deadline(), isCancelled: stopped)
        let length = try W.checkFrameLength(header.readUInt32LE(at: 0))
        let object = try W.parseMessage(stream.readExact(count: length, deadline: deadline(), isCancelled: stopped))
        guard case .string(let type)? = object["type"] else { throw W.Failure("missing type") }
        return (type, object)
    }

    private func write(_ message: W.Object, to stream: NetworkByteStream) throws {
        try stream.writeAll(W.encodeMessage(message), progressTimeout: configuration.writeTimeout, isCancelled: stopped)
        try stream.drain(progressTimeout: configuration.writeTimeout)
    }

    /// Sends `error` and lets it drain before the connection closes (TLS close_notify follows).
    private func send(_ failure: W.Failure, retryAfter: UInt64? = nil, to stream: NetworkByteStream) {
        guard W.errorCodes.contains(failure.code) else { return }
        var fields: W.Object = ["code": .string(failure.code)]
        if let retryAfter { fields["retry_after_ms"] = .integer(retryAfter) }
        try? stream.writeAll(W.encodeMessage(W.message("error", fields)), progressTimeout: 2)
        try? stream.flush(deadline: ProcessInfo.processInfo.systemUptime + 2)
        if failure.code != "protocol_error" { log("refused a tablet: \(failure.code)") }
    }

    private static func bytes(_ object: W.Object, _ key: String, _ size: Int) throws -> Data {
        guard case .string(let text)? = object[key] else { throw W.Failure("missing \(key)") }
        return try W.decodeBase64url(text, size: size)
    }

    /// Runs the pairing transaction. Returns true once `pair_accepted` was sent, false when the
    /// tablet left while waiting (its reservation stays, so it can retry or recover).
    private func pair(_ request: W.Object, id: UUID, stream: NetworkByteStream) throws -> Bool {
        let peerID = try Self.bytes(request, "peer_id", 16)
        condition.withLock { handshakes[id]?.peerID = peerID }
        let isNew: Bool
        let label: String
        if request["type"] == .string("pin_pair_start") {
            let opening = try invitations.pinInvitation(for: peerID)
            let session = Self.random(16), nonce = Self.random(32)
            try write(W.message("challenge", ["session_id": .string(W.base64url(session)),
                                              "nonce": .string(W.base64url(nonce))]), to: stream)
            let reply = try receive(stream)
            guard reply.type == "pin_pair_request", try Self.bytes(reply.object, "peer_id", 16) == peerID,
                  case .string(let name)? = reply.object["label"] else { throw W.Failure("unexpected PIN response") }
            label = name
            isNew = try invitations.reserveWithPin(
                invitationID: opening, peerID: peerID, secret: Self.bytes(reply.object, "secret", 32),
                label: label, sessionID: session, nonce: nonce, mac: Self.bytes(reply.object, "mac", 32))
        } else {
            guard case .string(let name)? = request["label"] else { throw W.Failure("missing label") }
            label = name
            isNew = try invitations.reserve(
                invitationID: Self.bytes(request, "invitation_id", 16), token: Self.bytes(request, "token", 32),
                peerID: peerID, secret: Self.bytes(request, "secret", 32), label: label)
        }
        if isNew { log("pairing request from \(label)") }
        try write(W.message("pair_pending"), to: stream)
        while true {
            switch invitations.outcome(for: peerID) {
            case .accepted:
                try write(W.message("pair_accepted"), to: stream)
                log("paired \(label)")
                return true
            case .rejected:
                throw W.Failure("pairing declined", code: "rejected")
            case .waiting:
                break
            }
            // The tablet must stay silent while the user decides.
            do {
                let early = try stream.read(
                    maxLength: 1, deadline: ProcessInfo.processInfo.systemUptime + 0.1, isCancelled: stopped)
                if early.isEmpty { return false }
                throw W.Failure("message while waiting for approval")
            } catch ByteStreamError.timedOut {
                continue
            }
        }
    }

    /// Challenge, proof, slot. Returns true when the stream was handed to the slot.
    private func connect(_ request: W.Object, id: UUID, stream: NetworkByteStream) throws -> Bool {
        let peerID = try Self.bytes(request, "peer_id", 16)
        condition.withLock { handshakes[id]?.peerID = peerID }
        if proofFailuresExceeded(peerID) {
            send(W.Failure("proof failures", code: "rate_limited"), retryAfter: configuration.rateLimitRetryMillis, to: stream)
            return false
        }
        guard let secret = peers.secret(for: peerID) else { throw W.Failure("unknown peer", code: "revoked") }
        let sessionID = Self.random(16)
        let nonce = Self.random(32)
        try write(
            W.message("challenge", ["session_id": .string(W.base64url(sessionID)), "nonce": .string(W.base64url(nonce))]),
            to: stream)
        let proof = try receive(stream)
        guard proof.type == "proof" else { throw W.Failure("expected proof") }
        guard try W.verifyProof(
            secret: secret, pin: identity.pin, peerID: peerID, sessionID: sessionID, nonce: nonce,
            mac: Self.bytes(proof.object, "mac", 32))
        else {
            recordProofFailure(peerID)
            throw W.Failure("proof mismatch", code: "invalid_proof")
        }
        // Revocation or Stop may have happened while the tablet computed its proof.
        guard isEnabled, peers.isTrusted(peerID) else { throw W.Failure("revoked during proof", code: "revoked") }
        let label = peers.label(for: peerID) ?? ""
        let session = Session(peerID: peerID, label: label, stream: stream, localEndpoint: stream.localEndpoint, token: UUID())
        let granted = try condition.withLock { () -> Bool in
            guard enabled, slot == nil, waitingConsumers > 0 else { return false }
            guard !stream.hasPendingInput else { throw W.Failure("message before session_ready") }
            slot = (session, false)
            return true
        }
        stream.readsAhead = false  // the session reads at its own pace
        guard granted else {
            send(W.Failure("slot taken", code: "busy"), retryAfter: configuration.busyRetryMillis, to: stream)
            return false
        }
        do {
            try write(W.message("session_ready"), to: stream)
        } catch {
            release(session)
            throw error
        }
        peers.markConnected(peerID)
        log("\(label) connected")
        condition.withLock { condition.broadcast() }
        return true
    }

    private func proofFailuresExceeded(_ peerID: Data) -> Bool {
        condition.withLock { proofFailures.count(peerID, now: Date()) >= configuration.maxProofFailuresPerPeerPerMinute }
    }

    private func recordProofFailure(_ peerID: Data) {
        condition.withLock { proofFailures.record(peerID, now: Date()) }
    }

    /// For tests: how many admitted connections from `address` count towards its limit.
    func recentAttempts(from address: String) -> Int {
        condition.withLock { attempts.count(address, now: Date()) }
    }

    static func random(_ count: Int) -> Data {
        var generator = SystemRandomNumberGenerator()
        return Data((0..<count).map { _ in UInt8.random(in: 0...255, using: &generator) })
    }

    static func address(of endpoint: NWEndpoint) -> String? {
        guard case .hostPort(let host, _) = endpoint else { return nil }
        switch host {
        case .ipv4(let address): return LocalNetworkPolicy.format(Array(address.rawValue))
        case .ipv6(let address): return LocalNetworkPolicy.format(Array(address.rawValue))
        default: return nil
        }
    }

    /// The local end `endpoint` describes. The interface in its address (an IPv6 zone) comes before
    /// `pathInterfaceName`. Nil for names and other endpoints without an IP address.
    static func localEndpoint(of endpoint: NWEndpoint, pathInterfaceName: String?) -> ActiveLocalEndpoint? {
        guard case .hostPort(let host, _) = endpoint,
            let bytes = address(of: endpoint).flatMap(LocalNetworkPolicy.parse)
        else { return nil }
        let own: NWInterface?
        switch host {
        case .ipv4(let address): own = address.interface
        case .ipv6(let address): own = address.interface
        default: own = nil
        }
        return ActiveLocalEndpoint(address: Data(bytes), interfaceName: own?.name ?? pathInterfaceName)
    }

    /// The local end of an established connection. The path names its interface only when it has one.
    static func localEndpoint(of path: NWPath) -> ActiveLocalEndpoint? {
        let interfaces = path.availableInterfaces
        return path.localEndpoint.flatMap {
            localEndpoint(of: $0, pathInterfaceName: interfaces.count == 1 ? interfaces[0].name : nil)
        }
    }
}
