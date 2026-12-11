import Foundation
import Security

/// Where pairing secrets live. Production uses the keychain; tests use `InMemorySecretStore`.
protocol SecretStore: AnyObject {
    func set(_ secret: Data, account: String) throws
    func get(account: String) throws -> Data?
    func remove(account: String) throws
    func accounts() throws -> [String]
}

/// Generic-password items, one per tablet, in the login keychain (or a `TemporaryKeychain`).
final class KeychainSecretStore: SecretStore {
    static let service = "com.rokpolar.otter.wifi.peer"
    private let keychain: SecKeychain?

    init(keychain: SecKeychain? = nil) {
        self.keychain = keychain
    }

    private func query(_ account: String?) -> [CFString: Any] {
        var query: [CFString: Any] = [kSecClass: kSecClassGenericPassword, kSecAttrService: Self.service]
        if let account { query[kSecAttrAccount] = account }
        if let keychain { query[kSecMatchSearchList] = [keychain] }
        return query
    }

    func set(_ secret: Data, account: String) throws {
        try remove(account: account)
        var add = query(account)
        add.removeValue(forKey: kSecMatchSearchList)
        add[kSecValueData] = secret
        add[kSecAttrLabel] = "Otter Wi-Fi tablet"
        if let keychain { add[kSecUseKeychain] = keychain }
        try check(SecItemAdd(add as CFDictionary, nil))
    }

    func get(account: String) throws -> Data? {
        var search = query(account)
        search[kSecReturnData] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(search as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        try check(status)
        return result as? Data
    }

    func remove(account: String) throws {
        let status = SecItemDelete(query(account) as CFDictionary)
        if status != errSecItemNotFound { try check(status) }
    }

    func accounts() throws -> [String] {
        var search = query(nil)
        search[kSecReturnAttributes] = true
        search[kSecMatchLimit] = kSecMatchLimitAll
        var result: CFTypeRef?
        let status = SecItemCopyMatching(search as CFDictionary, &result)
        if status == errSecItemNotFound { return [] }
        try check(status)
        return (result as? [[CFString: Any]] ?? []).compactMap { $0[kSecAttrAccount] as? String }
    }
}

final class InMemorySecretStore: SecretStore {
    private let lock = NSLock()
    private var items: [String: Data] = [:]
    /// Lets a test fail the next write, as a locked or full keychain would.
    var failWrites = false

    func set(_ secret: Data, account: String) throws {
        try lock.withLock {
            if failWrites { throw NSError(domain: NSOSStatusErrorDomain, code: Int(errSecWrPerm)) }
            items[account] = secret
        }
    }

    func get(account: String) throws -> Data? { lock.withLock { items[account] } }
    func remove(account: String) throws { lock.withLock { _ = items.removeValue(forKey: account) } }
    func accounts() throws -> [String] { lock.withLock { Array(items.keys) } }
}

/// A tablet this Mac trusts. Only non-secret facts; the secret stays in the `SecretStore`.
struct PairedTablet: Codable, Equatable, Identifiable {
    /// base64url of the 16-byte peer ID; also the keychain account name.
    let id: String
    let label: String
    let pairedAt: Date
    var lastConnectedAt: Date?
}

/// Trusted tablets: secrets in a `SecretStore`, labels and dates in `UserDefaults`.
///
/// Commit order makes a crash safe at every step: the secret is written first and the metadata
/// list last, and only a tablet in the list is trusted. A secret left without metadata (a crash
/// between the two writes) is never used and is removed on the next load. Revocation removes the
/// metadata first, so authentication stops at once even if deleting the secret fails, then tells
/// `onRevoke` so an active session can be closed.
final class PeerStore {
    static let defaultsKey = "wifiPairedTablets"

    private let secrets: SecretStore
    private let defaults: UserDefaults
    private let lock = NSLock()
    private var cache: [PairedTablet]
    /// Called after a revocation, on the revoking thread, with the peer ID.
    var onRevoke: ((Data) -> Void)?

    init(secrets: SecretStore, defaults: UserDefaults) {
        self.secrets = secrets
        self.defaults = defaults
        cache = Self.decode(defaults.data(forKey: Self.defaultsKey))
        pruneOrphans()
    }

    var tablets: [PairedTablet] { lock.withLock { cache } }

    /// The secret of a trusted tablet, or nil when it is unknown or revoked.
    func secret(for peerID: Data) -> Data? {
        let id = WifiContract.base64url(peerID)
        guard lock.withLock({ cache.contains { $0.id == id } }) else { return nil }
        return try? secrets.get(account: id)
    }

    func isTrusted(_ peerID: Data) -> Bool { secret(for: peerID) != nil }

    /// Stores a new pairing durably; returns only after both writes succeeded.
    func commit(peerID: Data, secret: Data, label: String, now: Date = Date()) throws {
        let id = WifiContract.base64url(peerID)
        try secrets.set(secret, account: id)
        try lock.withLock {
            var next = cache.filter { $0.id != id }
            next.append(PairedTablet(id: id, label: label, pairedAt: now, lastConnectedAt: nil))
            try save(next)
            cache = next
        }
    }

    func markConnected(_ peerID: Data, now: Date = Date()) {
        let id = WifiContract.base64url(peerID)
        lock.withLock {
            guard let index = cache.firstIndex(where: { $0.id == id }) else { return }
            var next = cache
            next[index].lastConnectedAt = now
            if (try? save(next)) != nil { cache = next }
        }
    }

    func label(for peerID: Data) -> String? {
        let id = WifiContract.base64url(peerID)
        return lock.withLock { cache.first { $0.id == id }?.label }
    }

    /// Stops trusting a tablet immediately and closes its session through `onRevoke`.
    func revoke(_ peerID: Data) {
        let id = WifiContract.base64url(peerID)
        lock.withLock {
            let next = cache.filter { $0.id != id }
            // Even if saving fails, the in-memory list no longer trusts the tablet.
            try? save(next)
            cache = next
        }
        try? secrets.remove(account: id)
        onRevoke?(peerID)
    }

    private func save(_ tablets: [PairedTablet]) throws {
        defaults.set(try JSONEncoder().encode(tablets), forKey: Self.defaultsKey)
    }

    private func pruneOrphans() {
        let known = Set(cache.map(\.id))
        for account in (try? secrets.accounts()) ?? [] where !known.contains(account) {
            try? secrets.remove(account: account)
        }
    }

    private static func decode(_ data: Data?) -> [PairedTablet] {
        guard let data else { return [] }
        return (try? JSONDecoder().decode([PairedTablet].self, from: data)) ?? []
    }
}

private func check(_ status: OSStatus) throws {
    guard status == errSecSuccess else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(status)) }
}
