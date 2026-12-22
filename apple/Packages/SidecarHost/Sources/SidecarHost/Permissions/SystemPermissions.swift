import AppKit
import ApplicationServices
import CoreGraphics

@MainActor
enum ScreenRecordingSettings {
    private(set) static var didRequestAccess = false

    static func requestIfNeeded() -> Bool {
        if CGPreflightScreenCaptureAccess() { return true }
        // Request only when the user presses the permission button. macOS records
        // Otter in its privacy list and owns the permission dialog.
        guard !didRequestAccess else { return false }
        didRequestAccess = true
        PermissionRecord.standard?.clearIfStale(.screenRecording)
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

/// Accessibility lets Otter turn tablet touches and pen strokes into Mac input. The window
/// explains this first; macOS shows its own prompt only when the user presses the button.
@MainActor
enum InputPermission {
    private(set) static var didRequestAccess = false

    static func request() {
        guard !AXIsProcessTrusted(), !didRequestAccess else {
            _ = open()
            return
        }
        didRequestAccess = true
        PermissionRecord.standard?.clearIfStale(.accessibility)
        _ = AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary)
    }

    static func open() -> Bool {
        let accessibility = URL(
            string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")!
        return NSWorkspace.shared.open(accessibility)
    }
}
