import Foundation

/// Where pairing secrets live. Production uses a private file; tests use `InMemorySecretStore`.
protocol SecretStore: AnyObject {
    func set(_ secret: Data, account: String) throws
    func get(account: String) throws -> Data?
    func remove(account: String) throws
    func accounts() throws -> [String]
}

/// Every tablet's secret in one of the `PrivateFiles`, keyed by account.
final class FileSecretStore: SecretStore {
    private static let file = "tablet-secrets"
    private let files: PrivateFiles
    private let lock = NSLock()

    init(files: PrivateFiles = .standard) {
        self.files = files
    }

    private func load() throws -> [String: Data] {
        guard let data = try files.read(Self.file) else { return [:] }
        return try JSONDecoder().decode([String: Data].self, from: data)
    }

    private func save(_ items: [String: Data]) throws {
        try files.write(JSONEncoder().encode(items), to: Self.file)
    }

    func set(_ secret: Data, account: String) throws {
        try lock.withLock {
            var items = try load()
            items[account] = secret
            try save(items)
        }
    }

    func get(account: String) throws -> Data? { try lock.withLock { try load()[account] } }

    func remove(account: String) throws {
        try lock.withLock {
            var items = try load()
            if items.removeValue(forKey: account) != nil { try save(items) }
        }
    }

    func accounts() throws -> [String] { try lock.withLock { Array(try load().keys) } }
}

final class InMemorySecretStore: SecretStore {
    private let lock = NSLock()
    private var items: [String: Data] = [:]
    /// Lets a test fail the next write, as a locked or full keychain would.
    var failWrites = false
    /// Lets a test fail reads, as a briefly unreadable secrets file would.
    var failReads = false
    /// Lets a test hold a read, as a slow disk would. Called on the reading thread.
    var onRead: () -> Void = {}

    func set(_ secret: Data, account: String) throws {
        try lock.withLock {
            if failWrites { throw NSError(domain: NSOSStatusErrorDomain, code: Int(wrPermErr)) }
            items[account] = secret
        }
    }

    func get(account: String) throws -> Data? {
        onRead()
        return try lock.withLock {
            if failReads { throw NSError(domain: NSCocoaErrorDomain, code: NSFileReadUnknownError) }
            return items[account]
        }
    }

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
    enum CommitError: Error, Equatable {
        /// `maxTablets` are saved already; one must be removed first.
        case full
        /// The peer ID is saved already. A pairing never replaces a saved secret.
        case alreadyPaired
    }

    static let defaultsKey = "wifiPairedTablets"
    /// The same limit as the Windows and Linux host. A longer list saved by an older build is kept.
    static let maxTablets = 64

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

    /// Whether a tablet is saved, whether or not its secret can be read right now. Pairing checks
    /// this instead of `isTrusted`, so a failed read never lets a request replace a saved secret.
    func isPaired(_ peerID: Data) -> Bool {
        let id = WifiContract.base64url(peerID)
        return lock.withLock { cache.contains { $0.id == id } }
    }

    /// Stores a new pairing durably; returns only after both writes succeeded. Throws a
    /// `CommitError`, before writing anything, when the tablet is saved already or the list is full.
    func commit(peerID: Data, secret: Data, label: String, now: Date = Date()) throws {
        let id = WifiContract.base64url(peerID)
        try lock.withLock {
            guard !cache.contains(where: { $0.id == id }) else { throw CommitError.alreadyPaired }
            guard cache.count < Self.maxTablets else { throw CommitError.full }
            try secrets.set(secret, account: id)
            let next = cache + [PairedTablet(id: id, label: label, pairedAt: now, lastConnectedAt: nil)]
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

    /// Drops secrets without a tablet, and tablets without a secret: those can never connect, as
    /// when they were paired by a build that kept secrets in the keychain.
    private func pruneOrphans() {
        guard let accounts = try? secrets.accounts() else { return }
        let known = Set(cache.map(\.id))
        for account in accounts where !known.contains(account) {
            try? secrets.remove(account: account)
        }
        let usable = cache.filter { accounts.contains($0.id) }
        if usable.count != cache.count, (try? save(usable)) != nil { cache = usable }
    }

    private static func decode(_ data: Data?) -> [PairedTablet] {
        guard let data else { return [] }
        return (try? JSONDecoder().decode([PairedTablet].self, from: data)) ?? []
    }
}
