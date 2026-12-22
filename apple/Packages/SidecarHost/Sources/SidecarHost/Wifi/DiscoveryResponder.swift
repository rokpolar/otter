import Darwin
import Foundation

/// The host side of OTDC UDP discovery (docs/WIFI-PROTOCOL.md): answers PROBE with a unicast
/// REPLY and multicasts ANNOUNCE at 0, 1 and 3 s after sharing starts, the served interfaces
/// change, or a pairing invitation opens.
///
/// Discovery only helps a tablet find an address; the tablet still checks the pinned key over
/// TLS, so nothing here is secret. Probes are answered only from peers the listener would accept
/// (`LocalNetworkPolicy.allows`), and at most `repliesPerWindow` times per address per window.
/// IPv4 only in v1.
final class DiscoveryResponder {
    typealias W = WifiContract

    struct Configuration {
        var port: UInt16 = W.discoveryPort
        /// Tests answer unicast probes on loopback without joining the group.
        var joinGroup = true
        var announceDelays: [TimeInterval] = [0, 1, 3]
        var repliesPerWindow = 4
        var replyWindow: TimeInterval = 2
        var interfaceCheckInterval: TimeInterval = 3
    }

    /// What ANNOUNCE and REPLY say about this host.
    struct Advert: Equatable {
        var tcpPort: UInt16
        var hostHint: Data
        var label: String
        var pairingOpen: Bool
    }

    private let configuration: Configuration
    private let policy: () -> LocalNetworkPolicy
    private let accepts: (String) -> Bool
    private let lock = NSLock()
    // Guarded by `lock`.
    private var advert: Advert
    private var running = false
    private var fd: Int32 = -1
    /// A byte written here wakes the worker, which otherwise sleeps until a probe or its next job.
    private var wake: (read: Int32, write: Int32) = (-1, -1)
    private var announceAt: [TimeInterval] = []
    private var worker: Thread?
    private let finished = DispatchSemaphore(value: 0)
    // Worker thread only.
    private var joined: [[UInt8]] = []
    private var replies: [[UInt8]: [TimeInterval]] = [:]

    var log: (String) -> Void = { DiagnosticsLog.shared.add("Wi-Fi discovery: \($0)") }

    /// `accepts` decides which probe sources get a reply; by default the peers the listener
    /// would accept.
    init(advert: Advert, configuration: Configuration = Configuration(),
         policy: @escaping () -> LocalNetworkPolicy = LocalNetworkPolicy.current,
         accepts: ((String) -> Bool)? = nil) {
        self.advert = advert
        self.configuration = configuration
        self.policy = policy
        self.accepts = accepts ?? { policy().allows($0) }
    }

    /// Binds the UDP port and starts answering. Returns the bound port.
    @discardableResult
    func start() throws -> UInt16 {
        let socket = Darwin.socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP)
        guard socket >= 0 else { throw POSIXError(.init(rawValue: errno) ?? .EIO) }
        var on: Int32 = 1
        setsockopt(socket, SOL_SOCKET, SO_REUSEADDR, &on, socklen_t(MemoryLayout<Int32>.size))
        setsockopt(socket, SOL_SOCKET, SO_REUSEPORT, &on, socklen_t(MemoryLayout<Int32>.size))
        var ttl: UInt8 = 1
        setsockopt(socket, IPPROTO_IP, IP_MULTICAST_TTL, &ttl, socklen_t(MemoryLayout<UInt8>.size))
        var address = sockaddr_in()
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        address.sin_family = sa_family_t(AF_INET)
        address.sin_port = configuration.port.bigEndian
        address.sin_addr.s_addr = configuration.joinGroup ? INADDR_ANY : inet_addr("127.0.0.1")
        let bound = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(socket, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bound == 0 else {
            let code = errno
            close(socket)
            throw POSIXError(.init(rawValue: code) ?? .EADDRINUSE)
        }
        var actual = sockaddr_in()
        var length = socklen_t(MemoryLayout<sockaddr_in>.size)
        _ = withUnsafeMutablePointer(to: &actual) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(socket, $0, &length) }
        }
        var ends: [Int32] = [-1, -1]
        guard pipe(&ends) == 0 else {
            let code = errno
            close(socket)
            throw POSIXError(.init(rawValue: code) ?? .EMFILE)
        }
        _ = fcntl(ends[1], F_SETFL, O_NONBLOCK)
        let thread = Thread { [weak self] in self?.run() }
        thread.name = "OtterDiscovery"
        lock.withLock {
            fd = socket
            wake = (ends[0], ends[1])
            running = true
            worker = thread
        }
        thread.start()
        announce()
        return UInt16(bigEndian: actual.sin_port)
    }

    /// Stops answering and closes the socket. Waits briefly for the worker to leave.
    func stop() {
        let wasRunning = lock.withLock { () -> Bool in
            defer { running = false }
            wakeWorker()
            return running
        }
        guard wasRunning else { return }
        _ = finished.wait(timeout: .now() + 2)
    }

    /// Updates what the host advertises; a newly opened invitation is announced at once.
    func update(_ next: Advert) {
        let opened = lock.withLock { () -> Bool in
            defer { advert = next }
            return next.pairingOpen && !advert.pairingOpen
        }
        if opened { announce() }
    }

    /// Schedules ANNOUNCE at the configured delays from now.
    func announce() {
        let now = ProcessInfo.processInfo.systemUptime
        lock.withLock {
            announceAt = configuration.announceDelays.map { now + $0 }
            wakeWorker()
        }
    }

    /// Called with `lock` held, so the pipe can't be closed meanwhile.
    private func wakeWorker() {
        guard wake.write >= 0 else { return }
        var byte: UInt8 = 0
        _ = Darwin.write(wake.write, &byte, 1)
    }

    // MARK: - Worker

    private func run() {
        let (socket, wakeEnd) = lock.withLock { (fd, wake.read) }
        defer {
            for address in joined { membership(socket, address, add: false) }
            joined = []
            close(socket)
            lock.withLock {
                fd = -1
                close(wake.read)
                close(wake.write)
                wake = (-1, -1)
            }
            finished.signal()
        }
        var nextInterfaceCheck: TimeInterval = 0
        var buffer = [UInt8](repeating: 0, count: W.maxDiscoveryDatagram + 1)
        while lock.withLock({ running }) {
            let now = ProcessInfo.processInfo.systemUptime
            if configuration.joinGroup, now >= nextInterfaceCheck {
                nextInterfaceCheck = now + configuration.interfaceCheckInterval
                refreshMemberships(socket)
            }
            let due = lock.withLock { () -> Bool in
                guard let first = announceAt.first, first <= now else { return false }
                announceAt.removeFirst()
                return true
            }
            if due { sendAnnounce(socket) }

            var next = lock.withLock { announceAt.first } ?? .infinity
            if configuration.joinGroup { next = min(next, nextInterfaceCheck) }
            let wait = next.isFinite ? Int32(max(0, (next - now) * 1000).rounded(.up)) : -1
            var descriptors = [
                pollfd(fd: socket, events: Int16(POLLIN), revents: 0),
                pollfd(fd: wakeEnd, events: Int16(POLLIN), revents: 0),
            ]
            guard poll(&descriptors, 2, wait) > 0 else { continue }
            if descriptors[1].revents != 0 {
                var bytes = [UInt8](repeating: 0, count: 16)
                _ = Darwin.read(wakeEnd, &bytes, bytes.count)
            }
            guard descriptors[0].revents != 0 else { continue }
            var source = sockaddr_in()
            var length = socklen_t(MemoryLayout<sockaddr_in>.size)
            let count = withUnsafeMutablePointer(to: &source) { pointer in
                pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                    recvfrom(socket, &buffer, buffer.count, 0, $0, &length)
                }
            }
            guard count > 0 else { continue }
            handle(Data(buffer[0..<count]), from: source, socket: socket)
        }
    }

    private func handle(_ datagram: Data, from source: sockaddr_in, socket: Int32) {
        guard let probe = W.Discovery(datagram: datagram), probe.kind == .probe else { return }
        let address = withUnsafeBytes(of: source.sin_addr) { Array($0) }
        guard let text = LocalNetworkPolicy.format(address), accepts(text), allowReply(to: address)
        else { return }
        let current = lock.withLock { advert }
        let reply = W.Discovery(
            kind: .reply, requestID: probe.requestID, pairingOpen: current.pairingOpen,
            tcpPort: current.tcpPort, hostHint: current.hostHint, label: current.label)
        var destination = source
        send(reply.serialized, to: &destination, socket: socket)
    }

    private func allowReply(to address: [UInt8]) -> Bool {
        let now = ProcessInfo.processInfo.systemUptime
        let recent = (replies[address] ?? []).filter { now - $0 < configuration.replyWindow }
        guard recent.count < configuration.repliesPerWindow else {
            replies[address] = recent
            return false
        }
        replies[address] = recent + [now]
        if replies.count > 256 {
            replies = replies.filter { $0.value.contains { now - $0 < configuration.replyWindow } }
        }
        return true
    }

    private func sendAnnounce(_ socket: Int32) {
        let current = lock.withLock { advert }
        let announce = W.Discovery(
            kind: .announce, requestID: Data(count: 8), pairingOpen: current.pairingOpen,
            tcpPort: current.tcpPort, hostHint: current.hostHint, label: current.label)
        var group = sockaddr_in()
        group.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        group.sin_family = sa_family_t(AF_INET)
        group.sin_port = configuration.port.bigEndian
        group.sin_addr.s_addr = inet_addr(W.discoveryGroup)
        let interfaces = configuration.joinGroup ? joined : [[127, 0, 0, 1]]
        for address in interfaces {
            var outgoing = in_addr()
            withUnsafeMutableBytes(of: &outgoing) { $0.copyBytes(from: address) }
            setsockopt(socket, IPPROTO_IP, IP_MULTICAST_IF, &outgoing, socklen_t(MemoryLayout<in_addr>.size))
            send(announce.serialized, to: &group, socket: socket)
        }
    }

    /// Joins the group on each served IPv4 interface and leaves it on interfaces that went away.
    /// A change triggers a new round of ANNOUNCE.
    private func refreshMemberships(_ socket: Int32) {
        let wanted = policy().ipv4Interfaces.map(\.address)
        guard wanted != joined else { return }
        for address in joined where !wanted.contains(address) { membership(socket, address, add: false) }
        for address in wanted where !joined.contains(address) { membership(socket, address, add: true) }
        let hadInterfaces = !joined.isEmpty
        joined = wanted
        if hadInterfaces || !wanted.isEmpty {
            log("serving \(wanted.count) interface(s)")
            announce()
        }
    }

    private func membership(_ socket: Int32, _ address: [UInt8], add: Bool) {
        var request = ip_mreq()
        request.imr_multiaddr.s_addr = inet_addr(W.discoveryGroup)
        withUnsafeMutableBytes(of: &request.imr_interface) { $0.copyBytes(from: address) }
        let result = setsockopt(
            socket, IPPROTO_IP, add ? IP_ADD_MEMBERSHIP : IP_DROP_MEMBERSHIP, &request,
            socklen_t(MemoryLayout<ip_mreq>.size))
        if result != 0, add { log("couldn't join the discovery group on an interface (errno \(errno))") }
    }

    private func send(_ data: Data, to destination: inout sockaddr_in, socket: Int32) {
        _ = data.withUnsafeBytes { bytes in
            withUnsafePointer(to: &destination) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                    sendto(socket, bytes.baseAddress, bytes.count, 0, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
                }
            }
        }
    }
}
