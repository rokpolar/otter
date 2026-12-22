import Foundation

/// Small files only this user can read: the Wi-Fi key and the tablets' pairing secrets.
///
/// Files rather than the login keychain: Otter's signature has no Apple team, so the keychain ties
/// access to one exact build and asks for the login password again after every update.
struct PrivateFiles {
    let directory: URL

    /// `~/Library/Application Support/Otter/Wi-Fi`
    static var standard: PrivateFiles {
        PrivateFiles(directory: URL.applicationSupportDirectory.appending(path: "Otter/Wi-Fi", directoryHint: .isDirectory))
    }

    /// Nil when the file does not exist; any other failure throws, so it is never taken for "new".
    func read(_ name: String) throws -> Data? {
        do {
            return try Data(contentsOf: directory.appending(path: name))
        } catch CocoaError.fileReadNoSuchFile {
            return nil
        }
    }

    /// Replaces the file in one step, so a crash leaves the old content or the new, never half.
    func write(_ data: Data, to name: String) throws {
        let files = FileManager.default
        try files.createDirectory(at: directory, withIntermediateDirectories: true)
        // Before any content: a folder that already existed may be open to others.
        try files.setAttributes([.posixPermissions: 0o700], ofItemAtPath: directory.path)
        // Secrets stay out of Time Machine, whose copies may be unencrypted.
        var folder = directory
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? folder.setResourceValues(values)

        let temporary = directory.appending(path: ".\(name).\(UUID().uuidString)")
        guard files.createFile(atPath: temporary.path, contents: data, attributes: [.posixPermissions: 0o600]) else {
            throw CocoaError(.fileWriteUnknown)
        }
        guard rename(temporary.path, directory.appending(path: name).path) == 0 else {
            let code = errno
            try? files.removeItem(at: temporary)
            throw NSError(domain: NSPOSIXErrorDomain, code: Int(code))
        }
    }

    func remove(_ name: String) throws {
        do {
            try FileManager.default.removeItem(at: directory.appending(path: name))
        } catch CocoaError.fileNoSuchFile {}
    }
}
