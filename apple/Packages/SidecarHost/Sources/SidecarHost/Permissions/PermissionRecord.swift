import Foundation
import Security

/// macOS ties a permission to the app's signature. After an update with another signature, System Settings still
/// shows Otter as allowed, but the permission no longer applies and switching it off and on does not help.
/// This remembers the signature each permission was last seen working with, so that Otter can remove such a dead
/// entry before it asks again. Removing an entry never allows anything: macOS asks the user as if for the first time.
struct PermissionRecord {
    enum Service: String {
        case screenRecording = "ScreenCapture"
        case accessibility = "Accessibility"

        var key: String { "permissionSignature.\(rawValue)" }
    }

    let signature: String
    let defaults: UserDefaults
    let reset: (Service) -> Bool

    static let standard: PermissionRecord? = {
        guard let bundleID = Bundle.main.bundleIdentifier, let signature = currentSignature() else { return nil }
        return PermissionRecord(signature: signature, defaults: .standard) { service in
            let tool = Process()
            tool.executableURL = URL(fileURLWithPath: "/usr/bin/tccutil")
            tool.arguments = ["reset", service.rawValue, bundleID]
            tool.standardOutput = FileHandle.nullDevice
            tool.standardError = FileHandle.nullDevice
            do { try tool.run() } catch { return false }
            tool.waitUntilExit()
            return tool.terminationStatus == 0
        }
    }()

    /// The permission works with this signature.
    func confirm(_ service: Service) {
        guard defaults.string(forKey: service.key) != signature else { return }
        defaults.set(signature, forKey: service.key)
    }

    /// Call when the permission is missing and the user asked for it. Clears once per signature, so a permission
    /// the user has turned on since then is left alone.
    func clearIfStale(_ service: Service) {
        guard defaults.string(forKey: service.key) != signature, reset(service) else { return }
        defaults.set(signature, forKey: service.key)
    }

    /// The requirement macOS stores with a permission: the certificate, or the exact build if signed ad hoc.
    private static func currentSignature() -> String? {
        var code: SecCode?
        var file: SecStaticCode?
        var requirement: SecRequirement?
        var text: CFString?
        guard SecCodeCopySelf([], &code) == errSecSuccess, let code,
            SecCodeCopyStaticCode(code, [], &file) == errSecSuccess, let file,
            SecCodeCopyDesignatedRequirement(file, [], &requirement) == errSecSuccess, let requirement,
            SecRequirementCopyString(requirement, [], &text) == errSecSuccess
        else { return nil }
        return text as String?
    }
}
