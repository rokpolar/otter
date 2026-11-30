import AppKit
import CoreGraphics

@MainActor
enum ScreenRecordingSettings {
    private(set) static var didRequestAccess = false

    static func requestIfNeeded() -> Bool {
        if CGPreflightScreenCaptureAccess() { return true }
        // Request only when the user presses the permission button. macOS records
        // MyApp in its privacy list and owns the permission dialog.
        guard !didRequestAccess else { return false }
        didRequestAccess = true
        return CGRequestScreenCaptureAccess()
    }

    static func open() -> Bool {
        let screenRecording = URL(
            string: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture")!
        if NSWorkspace.shared.open(screenRecording) { return true }
        let privacySettings = URL(
            string: "x-apple.systempreferences:com.apple.preference.security")!
        return NSWorkspace.shared.open(privacySettings)
    }
}
