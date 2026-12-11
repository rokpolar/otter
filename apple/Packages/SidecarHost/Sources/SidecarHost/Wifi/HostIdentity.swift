import Foundation
import Security

/// This Mac's Wi-Fi identity: a P-256 key that never leaves the keychain, a self-signed
/// certificate for it, and the SPKI pin tablets trust (docs/WIFI-PROTOCOL.md, TLS and certificate policy).
struct HostIdentity {
    let identity: SecIdentity
    let certificateDER: Data
    let pin: Data
}

/// Creates the identity on first use and loads it afterwards.
///
/// Storage: the user's login keychain by default. The data-protection keychain needs a
/// team-signed entitlement, which ad-hoc builds lack. Because macOS ties a login-keychain item's
/// access list to the app's code signature, an ad-hoc rebuild or update can show a one-time
/// "Otter wants to use the key" prompt; choosing Always Allow keeps the same key and pin, so paired
/// tablets keep working. Denying it leaves Wi-Fi unavailable until the user allows it or resets
/// the identity (which requires re-pairing every tablet). Tests and headless runs pass a
/// `TemporaryKeychain` instead, which never prompts.
final class HostIdentityStore {
    static let label = "Otter Wi-Fi Host"
    /// Certificates are reissued with the same key when fewer than this many seconds remain.
    static let renewalWindow: TimeInterval = 365 * 86_400

    private let keychain: SecKeychain?

    /// `keychain` nil means the user's default (login) keychain.
    init(keychain: SecKeychain? = nil) {
        self.keychain = keychain
    }

    func loadOrCreate(now: Date = Date()) throws -> HostIdentity {
        let key = try existingKey() ?? createKey()
        let keyHash = try Self.publicKeyHash(key)
        var certificate = try existingCertificate(keyHash: keyHash)
        if let current = certificate, Self.needsRenewal(current, now: now) {
            // Same key, so the pin and every pairing stay valid.
            try delete(certificateQuery(keyHash: keyHash))
            certificate = nil
        }
        if certificate == nil {
            certificate = try addCertificate(key: key, now: now)
        }
        var identity: SecIdentity?
        try check(SecIdentityCreateWithCertificate(keychain, certificate!, &identity))
        let der = SecCertificateCopyData(certificate!) as Data
        return HostIdentity(identity: identity!, certificateDER: der, pin: try WifiContract.spkiPin(certificateDER: der))
    }

    /// Deletes the key and certificate. The next `loadOrCreate` makes a new pin, so every
    /// paired tablet must pair again.
    func reset() throws {
        if let key = try existingKey() { try delete(certificateQuery(keyHash: Self.publicKeyHash(key))) }
        try delete(keyQuery())
    }

    // MARK: - Keychain items

    private func keyQuery() -> [CFString: Any] {
        var query: [CFString: Any] = [
            kSecClass: kSecClassKey, kSecAttrLabel: Self.label, kSecAttrKeyClass: kSecAttrKeyClassPrivate,
        ]
        if let keychain { query[kSecMatchSearchList] = [keychain] }
        return query
    }

    /// File-based keychains label a certificate with its subject name and ignore `kSecAttrLabel`,
    /// so the certificate is found by its public key hash, which also ties it to our key.
    private func certificateQuery(keyHash: Data) -> [CFString: Any] {
        var query: [CFString: Any] = [kSecClass: kSecClassCertificate, kSecAttrPublicKeyHash: keyHash]
        if let keychain { query[kSecMatchSearchList] = [keychain] }
        return query
    }

    static func publicKeyHash(_ key: SecKey) throws -> Data {
        guard let attributes = SecKeyCopyAttributes(key) as? [CFString: Any],
            let hash = attributes[kSecAttrApplicationLabel] as? Data
        else { throw WifiContract.Failure("key hash unavailable") }
        return hash
    }

    private func existingKey() throws -> SecKey? {
        var search = keyQuery()
        search[kSecReturnRef] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(search as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        try check(status)
        return (result as! SecKey)
    }

    private func existingCertificate(keyHash: Data) throws -> SecCertificate? {
        var search = certificateQuery(keyHash: keyHash)
        search[kSecReturnRef] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(search as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        try check(status)
        return (result as! SecCertificate)
    }

    private func createKey() throws -> SecKey {
        var privateAttributes: [CFString: Any] = [kSecAttrIsPermanent: true, kSecAttrLabel: Self.label]
        privateAttributes[kSecAttrIsExtractable] = false
        var attributes: [CFString: Any] = [
            kSecAttrKeyType: kSecAttrKeyTypeECSECPrimeRandom,
            kSecAttrKeySizeInBits: 256,
            kSecPrivateKeyAttrs: privateAttributes,
        ]
        if let keychain { attributes[kSecUseKeychain] = keychain }
        var error: Unmanaged<CFError>?
        guard let key = SecKeyCreateRandomKey(attributes as CFDictionary, &error) else {
            throw error!.takeRetainedValue()
        }
        return key
    }

    private func addCertificate(key: SecKey, now: Date) throws -> SecCertificate {
        var error: Unmanaged<CFError>?
        guard let publicKey = SecKeyCopyPublicKey(key),
            let point = SecKeyCopyExternalRepresentation(publicKey, &error) as Data?
        else { throw error?.takeRetainedValue() ?? WifiContract.Failure("public key unavailable") }
        let der = try SelfSignedCertificate.make(key: key, publicPoint: point, now: now)
        guard let certificate = SecCertificateCreateWithData(nil, der as CFData) else {
            throw WifiContract.Failure("certificate rejected by Security.framework")
        }
        var add: [CFString: Any] = [kSecValueRef: certificate, kSecAttrLabel: Self.label]
        if let keychain { add[kSecUseKeychain] = keychain }
        try check(SecItemAdd(add as CFDictionary, nil))
        return certificate
    }

    private func delete(_ query: [CFString: Any]) throws {
        // SecItemDelete removes every match.
        let status = SecItemDelete(query as CFDictionary)
        if status != errSecItemNotFound { try check(status) }
    }

    static func needsRenewal(_ certificate: SecCertificate, now: Date) -> Bool {
        guard let notAfter = notAfter(certificate) else { return true }
        return notAfter.timeIntervalSince(now) < renewalWindow
    }

    static func notAfter(_ certificate: SecCertificate) -> Date? {
        let keys = [kSecOIDX509V1ValidityNotAfter] as CFArray
        guard let values = SecCertificateCopyValues(certificate, keys, nil) as? [CFString: Any],
            let entry = values[kSecOIDX509V1ValidityNotAfter] as? [CFString: Any],
            let seconds = entry[kSecPropertyKeyValue] as? NSNumber
        else { return nil }
        return Date(timeIntervalSinceReferenceDate: seconds.doubleValue)
    }
}

/// A throwaway file keychain for tests and headless runs: no user prompts, deleted on release.
final class TemporaryKeychain {
    let keychain: SecKeychain
    private let path: String

    init() throws {
        path = NSTemporaryDirectory() + "otter-wifi-\(UUID().uuidString).keychain"
        let password = UUID().uuidString
        var created: SecKeychain?
        try check(SecKeychainCreate(path, UInt32(password.utf8.count), password, false, nil, &created))
        keychain = created!
    }

    deinit {
        SecKeychainDelete(keychain)
        try? FileManager.default.removeItem(atPath: path)
    }
}

private func check(_ status: OSStatus) throws {
    guard status == errSecSuccess else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(status)) }
}

/// The certificate profile from docs/WIFI-PROTOCOL.md, built by hand so no dependency is needed:
/// X.509 v3, `CN=Otter Host` subject and issuer, 16-byte positive random serial,
/// ecdsa-with-SHA256, valid from one day before `now` for ten years, no extensions.
enum SelfSignedCertificate {
    static func make(key: SecKey, publicPoint: Data, now: Date) throws -> Data {
        let ecdsaSHA256 = Data([0x06, 0x08, 0x2A, 0x86, 0x48, 0xCE, 0x3D, 0x04, 0x03, 0x02])
        let ecPublicKey = Data([0x06, 0x07, 0x2A, 0x86, 0x48, 0xCE, 0x3D, 0x02, 0x01])
        let prime256v1 = Data([0x06, 0x08, 0x2A, 0x86, 0x48, 0xCE, 0x3D, 0x03, 0x01, 0x07])
        let commonName = Data([0x06, 0x03, 0x55, 0x04, 0x03])
        let name = der(0x30, der(0x31, der(0x30, commonName + der(0x0C, Data("Otter Host".utf8)))))
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(identifier: "UTC")
        formatter.dateFormat = "yyMMddHHmmss'Z'"
        let validity = der(
            0x30,
            der(0x17, Data(formatter.string(from: now.addingTimeInterval(-86_400)).utf8))
                + der(0x17, Data(formatter.string(from: now.addingTimeInterval(10 * 365 * 86_400)).utf8)))
        var serial = Data((0..<16).map { _ in UInt8.random(in: 0...255) })
        serial[0] = (serial[0] & 0x7F) | 0x01  // positive, and no leading zero byte
        let spki = der(0x30, der(0x30, ecPublicKey + prime256v1) + der(0x03, Data([0]) + publicPoint))
        let tbs = der(
            0x30,
            der(0xA0, der(0x02, Data([2]))) + der(0x02, serial) + der(0x30, ecdsaSHA256) + name + validity
                + name + spki)
        var error: Unmanaged<CFError>?
        guard
            let signature = SecKeyCreateSignature(key, .ecdsaSignatureMessageX962SHA256, tbs as CFData, &error)
                as Data?
        else { throw error!.takeRetainedValue() }
        return der(0x30, tbs + der(0x30, ecdsaSHA256) + der(0x03, Data([0]) + signature))
    }

    static func der(_ tag: UInt8, _ content: Data) -> Data {
        var out = Data([tag])
        if content.count < 0x80 {
            out.append(UInt8(content.count))
        } else {
            let length = withUnsafeBytes(of: UInt32(content.count).bigEndian, Array.init).drop { $0 == 0 }
            out.append(0x80 | UInt8(length.count))
            out.append(contentsOf: length)
        }
        return out + content
    }
}
