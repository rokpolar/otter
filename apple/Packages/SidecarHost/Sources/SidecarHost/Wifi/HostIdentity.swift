import Foundation
import Security

/// This Mac's Wi-Fi identity: a P-256 key that never leaves this Mac, a self-signed
/// certificate for it, and the SPKI pin tablets trust (docs/WIFI-PROTOCOL.md, TLS and certificate policy).
struct HostIdentity {
    let identity: SecIdentity
    let certificateDER: Data
    let pin: Data
}

/// Creates the identity on first use and loads it afterwards. The key and certificate are kept in
/// `PrivateFiles`, so loading them never shows a prompt.
final class HostIdentityStore {
    private static let keyFile = "host-key"
    private static let certificateFile = "host-certificate"
    /// Certificates are reissued with the same key when fewer than this many seconds remain.
    static let renewalWindow: TimeInterval = 365 * 86_400

    private let files: PrivateFiles

    init(files: PrivateFiles = .standard) {
        self.files = files
    }

    func loadOrCreate(now: Date = Date()) throws -> HostIdentity {
        let key = try existingKey() ?? createKey()
        // Same key, so the pin and every pairing stay valid when only the certificate is new.
        let certificate = try existingCertificate(for: key, now: now) ?? createCertificate(key: key, now: now)
        guard let identity = makeIdentity(nil, certificate, key)?.takeRetainedValue() else {
            throw WifiContract.Failure("identity unavailable")
        }
        let der = SecCertificateCopyData(certificate) as Data
        return HostIdentity(identity: identity, certificateDER: der, pin: try WifiContract.spkiPin(certificateDER: der))
    }

    /// Deletes the key and certificate. The next `loadOrCreate` makes a new pin, so every
    /// paired tablet must pair again.
    func reset() throws {
        try files.remove(Self.certificateFile)
        try files.remove(Self.keyFile)
    }

    private static let keyAttributes: [CFString: Any] = [
        kSecAttrKeyType: kSecAttrKeyTypeECSECPrimeRandom, kSecAttrKeySizeInBits: 256,
    ]

    private func existingKey() throws -> SecKey? {
        guard let data = try files.read(Self.keyFile) else { return nil }
        var attributes = Self.keyAttributes
        attributes[kSecAttrKeyClass] = kSecAttrKeyClassPrivate
        var error: Unmanaged<CFError>?
        guard let key = SecKeyCreateWithData(data as CFData, attributes as CFDictionary, &error) else {
            throw error!.takeRetainedValue()
        }
        return key
    }

    private func createKey() throws -> SecKey {
        var error: Unmanaged<CFError>?
        guard let key = SecKeyCreateRandomKey(Self.keyAttributes as CFDictionary, &error),
            let data = SecKeyCopyExternalRepresentation(key, &error) as Data?
        else { throw error!.takeRetainedValue() }
        try files.write(data, to: Self.keyFile)
        return key
    }

    /// Nil when the saved certificate is missing, belongs to another key or needs renewal.
    private func existingCertificate(for key: SecKey, now: Date) throws -> SecCertificate? {
        guard let der = try files.read(Self.certificateFile),
            let certificate = SecCertificateCreateWithData(nil, der as CFData),
            let certified = SecCertificateCopyKey(certificate),
            try Self.publicPoint(certified) == Self.publicPoint(SecKeyCopyPublicKey(key)),
            !Self.needsRenewal(certificate, now: now)
        else { return nil }
        return certificate
    }

    private func createCertificate(key: SecKey, now: Date) throws -> SecCertificate {
        let point = try Self.publicPoint(SecKeyCopyPublicKey(key))
        let der = try SelfSignedCertificate.make(key: key, publicPoint: point, now: now)
        guard let certificate = SecCertificateCreateWithData(nil, der as CFData) else {
            throw WifiContract.Failure("certificate rejected by Security.framework")
        }
        try files.write(der, to: Self.certificateFile)
        return certificate
    }

    private static func publicPoint(_ key: SecKey?) throws -> Data {
        var error: Unmanaged<CFError>?
        guard let key, let point = SecKeyCopyExternalRepresentation(key, &error) as Data? else {
            throw error?.takeRetainedValue() ?? WifiContract.Failure("public key unavailable")
        }
        return point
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

/// Pairs a certificate with a key held in memory. Security.framework has exported this since macOS
/// 10.12 but leaves it out of the public headers; the public ways need a keychain, or macOS 15
/// (`kSecImportToMemoryOnly`).
@_silgen_name("SecIdentityCreate")
private func makeIdentity(
    _ allocator: CFAllocator?, _ certificate: SecCertificate, _ key: SecKey
) -> Unmanaged<SecIdentity>?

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
