import Darwin
import Foundation

/// One address of an active network interface.
struct LocalInterface: Equatable {
    let name: String
    /// 4 or 16 bytes, network order.
    let address: [UInt8]
    let prefixLength: Int
}

/// Which interfaces the Wi-Fi listener serves and which peers it accepts.
///
/// The listener accepts a tablet only from a private, link-local or loopback address on the
/// subnet of an allowed interface: Wi-Fi, Ethernet, or the Internet Sharing bridge a Mac hotspot
/// uses. VPN tunnels and VM host-only networks are skipped by default (plan section 4), so a
/// tablet reached through a VPN or a guest network is refused before TLS application data.
struct LocalNetworkPolicy {
    let interfaces: [LocalInterface]

    /// Name prefixes of interfaces that are never served: VPN/tunnel, AirDrop/peer-to-peer,
    /// and VMware/VirtualBox host networks.
    static let excludedPrefixes = [
        "utun", "ipsec", "ppp", "tun", "tap", "gif", "stf", "awdl", "llw", "anpi", "vmnet", "vboxnet",
    ]

    static func isServed(_ name: String) -> Bool {
        !name.hasPrefix("lo") && !excludedPrefixes.contains { name.hasPrefix($0) }
    }

    /// The current allowed interfaces of this Mac, honouring the saved interface override.
    static func current() -> LocalNetworkPolicy {
        serving(allInterfaces(), selected: UserDefaults.standard.string(forKey: WifiSettings.Keys.interface) ?? "")
    }

    /// Keeps only the interfaces the listener serves: every served interface, or only `selected`
    /// when the user picked one. A picked interface may be one skipped by default (a VPN or VM
    /// bridge); if it is gone, nothing is served until it returns or the choice is cleared.
    static func serving(_ all: [LocalInterface], selected: String = "") -> LocalNetworkPolicy {
        guard !selected.isEmpty else { return LocalNetworkPolicy(interfaces: all.filter { isServed($0.name) }) }
        return LocalNetworkPolicy(interfaces: all.filter { $0.name == selected && !$0.name.hasPrefix("lo") })
    }

    /// Interfaces with a private address, for the override picker: name and first address.
    static func choices(_ all: [LocalInterface] = allInterfaces()) -> [(name: String, address: String)] {
        var seen = Set<String>()
        var result: [(name: String, address: String)] = []
        let usable = all.filter { !$0.name.hasPrefix("lo") && isPrivate($0.address) && !isLinkLocal($0.address) }
        for interface in usable.filter({ $0.address.count == 4 }) + usable.filter({ $0.address.count == 16 }) {
            guard seen.insert(interface.name).inserted, let text = format(interface.address) else { continue }
            result.append((interface.name, text))
        }
        return result.sorted { $0.name < $1.name }
    }

    /// The served private IPv4 addresses, for discovery and the `#<last-octet>` display.
    var ipv4Interfaces: [LocalInterface] {
        var seen = Set<[UInt8]>()
        return interfaces.filter {
            $0.address.count == 4 && Self.isPrivate($0.address) && !Self.isLinkLocal($0.address)
                && seen.insert($0.address).inserted
        }
    }

    /// True when a tablet at `host` (as Network.framework reports it) may connect.
    func allows(_ host: String) -> Bool {
        guard let address = Self.parse(host) else { return false }
        if Self.isLoopback(address) { return true }
        guard Self.isPrivate(address) else { return false }
        if address.count == 16, address[0] == 0xFE, address[1] & 0xC0 == 0x80 {
            // Link-local IPv6 is on-link by definition; any served interface with IPv6 may carry it.
            return interfaces.contains { $0.address.count == 16 }
        }
        return interfaces.contains { Self.sameSubnet(address, $0.address, prefix: $0.prefixLength) }
    }

    /// Invitation endpoints: private IPv4 first, then unique-local IPv6 (link-local needs a zone
    /// ID, which the endpoint grammar forbids). At most `WifiContract.maxEndpoints`.
    func endpoints(port: UInt16) -> [WifiContract.Endpoint] {
        let usable = interfaces.filter { Self.isPrivate($0.address) && !Self.isLinkLocal($0.address) }
        let ordered = usable.filter { $0.address.count == 4 } + usable.filter { $0.address.count == 16 }
        var seen = Set<String>()
        var result: [WifiContract.Endpoint] = []
        for interface in ordered {
            guard let text = Self.format(interface.address), seen.insert(text).inserted,
                let endpoint = try? WifiContract.parseEndpoint(
                    interface.address.count == 16 ? "[\(text)]:\(port)" : "\(text):\(port)")
            else { continue }
            result.append(endpoint)
            if result.count == WifiContract.maxEndpoints { break }
        }
        return result
    }

    // MARK: - Address helpers

    static func parse(_ host: String) -> [UInt8]? {
        var text = host
        if let zone = text.firstIndex(of: "%") { text = String(text[..<zone]) }
        if text.hasPrefix("["), text.hasSuffix("]") { text = String(text.dropFirst().dropLast()) }
        var v4 = in_addr()
        if inet_pton(AF_INET, text, &v4) == 1 { return withUnsafeBytes(of: v4) { Array($0) } }
        var v6 = in6_addr()
        guard inet_pton(AF_INET6, text, &v6) == 1 else { return nil }
        let bytes = withUnsafeBytes(of: v6) { Array($0) }
        // IPv4-mapped (::ffff:a.b.c.d) is judged as the IPv4 address it carries.
        if bytes[0..<10].allSatisfy({ $0 == 0 }), bytes[10] == 0xFF, bytes[11] == 0xFF { return Array(bytes[12...]) }
        return bytes
    }

    static func format(_ address: [UInt8]) -> String? {
        var buffer = [CChar](repeating: 0, count: Int(INET6_ADDRSTRLEN))
        let family = address.count == 4 ? AF_INET : AF_INET6
        let ok = address.withUnsafeBytes { inet_ntop(family, $0.baseAddress, &buffer, socklen_t(buffer.count)) }
        return ok == nil ? nil : String(cString: buffer)
    }

    static func isLoopback(_ a: [UInt8]) -> Bool {
        a.count == 4 ? a[0] == 127 : a == [UInt8](repeating: 0, count: 15) + [1]
    }

    static func isLinkLocal(_ a: [UInt8]) -> Bool {
        a.count == 4 ? (a[0] == 169 && a[1] == 254) : (a[0] == 0xFE && a[1] & 0xC0 == 0x80)
    }

    /// RFC 1918, IPv4 link-local, IPv6 link-local and unique-local. Carrier-grade NAT
    /// (100.64/10) is excluded: overlay VPNs such as Tailscale use it.
    static func isPrivate(_ a: [UInt8]) -> Bool {
        if a.count == 4 {
            return a[0] == 10 || (a[0] == 172 && a[1] & 0xF0 == 16) || (a[0] == 192 && a[1] == 168)
                || (a[0] == 169 && a[1] == 254)
        }
        return isLinkLocal(a) || a[0] & 0xFE == 0xFC
    }

    static func sameSubnet(_ a: [UInt8], _ b: [UInt8], prefix: Int) -> Bool {
        guard a.count == b.count, prefix >= 0 else { return false }
        var remaining = min(prefix, a.count * 8)
        for index in 0..<a.count where remaining > 0 {
            let bits = min(8, remaining)
            let mask = UInt8(truncatingIfNeeded: 0xFF << (8 - bits))
            if a[index] & mask != b[index] & mask { return false }
            remaining -= bits
        }
        return true
    }

    static func allInterfaces() -> [LocalInterface] {
        var head: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&head) == 0, let first = head else { return [] }
        defer { freeifaddrs(head) }
        var result: [LocalInterface] = []
        for entry in sequence(first: first, next: { $0.pointee.ifa_next }) {
            let flags = Int32(entry.pointee.ifa_flags)
            guard flags & IFF_UP != 0, flags & IFF_RUNNING != 0, let address = entry.pointee.ifa_addr,
                let netmask = entry.pointee.ifa_netmask
            else { continue }
            let name = String(cString: entry.pointee.ifa_name)
            switch Int32(address.pointee.sa_family) {
            case AF_INET:
                let a = address.withMemoryRebound(to: sockaddr_in.self, capacity: 1) {
                    withUnsafeBytes(of: $0.pointee.sin_addr) { Array($0) }
                }
                let m = netmask.withMemoryRebound(to: sockaddr_in.self, capacity: 1) {
                    withUnsafeBytes(of: $0.pointee.sin_addr) { Array($0) }
                }
                result.append(LocalInterface(name: name, address: a, prefixLength: m.prefixLength))
            case AF_INET6:
                let a = address.withMemoryRebound(to: sockaddr_in6.self, capacity: 1) {
                    withUnsafeBytes(of: $0.pointee.sin6_addr) { Array($0) }
                }
                let m = netmask.withMemoryRebound(to: sockaddr_in6.self, capacity: 1) {
                    withUnsafeBytes(of: $0.pointee.sin6_addr) { Array($0) }
                }
                result.append(LocalInterface(name: name, address: a, prefixLength: m.prefixLength))
            default:
                continue
            }
        }
        return result
    }
}

extension Array where Element == UInt8 {
    fileprivate var prefixLength: Int { reduce(0) { $0 + $1.nonzeroBitCount } }
}
