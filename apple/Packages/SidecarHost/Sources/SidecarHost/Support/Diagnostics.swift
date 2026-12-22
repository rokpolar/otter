import AppKit
import CoreGraphics
import Foundation

/// The last connection events, in memory only. The user copies them from the Sidecar window;
/// nothing is sent anywhere.
final class DiagnosticsLog {
    static let shared = DiagnosticsLog()

    private let capacity: Int
    private let lock = NSLock()
    private var lines: [String] = []
    private let clock: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "HH:mm:ss.SSS"
        return formatter
    }()

    init(capacity: Int = 200) {
        self.capacity = capacity
    }

    func add(_ text: String) {
        lock.lock()
        defer { lock.unlock() }
        lines.append("\(clock.string(from: Date())) \(text)")
        if lines.count > capacity { lines.removeFirst(lines.count - capacity) }
    }

    func recent() -> [String] {
        lock.lock()
        defer { lock.unlock() }
        return lines
    }
}

/// Plain text for the clipboard, shaped like the Android, Windows and Ubuntu reports.
enum DiagnosticsReport {
    static func build(facts: KeyValuePairs<String, String>, events: [String]) -> String {
        build(facts: facts.map { ($0.key, $0.value) }, events: events)
    }

    static func build(facts: [(String, String)], events: [String]) -> String {
        var text = "Otter host diagnostics\n"
        for (name, value) in facts { text += "\(name): \(value)\n" }
        text += "\nRecent events (\(events.count)):\n"
        text += events.isEmpty ? "none\n" : events.joined(separator: "\n") + "\n"
        return text
    }
}

enum Diagnostics {
    /// Puts the report on the clipboard. Nothing is sent.
    static func copy(state: AppState, wifi: WifiService) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(report(state: state, wifi: wifi), forType: .string)
    }

    private static func report(state: AppState, wifi: WifiService) -> String {
        let info = Bundle.main.infoDictionary ?? [:]
        let version = "\(info["CFBundleShortVersionString"] ?? "dev") (\(info["CFBundleVersion"] ?? "-"))"
        let snapshot = state.snapshot
        let picture = snapshot.video.map {
            "\($0.resolutionLabel), \(snapshot.measuredFps) of \($0.fps) fps, "
                + String(format: "%.1f of \($0.bitrateMbps) Mbps", snapshot.transferMbps)
        }
        return DiagnosticsReport.build(
            facts: [
                ("App", version),
                ("macOS", ProcessInfo.processInfo.operatingSystemVersionString),
                ("Connection", state.transportMode.rawValue),
                ("Settings", state.preferences.diagnosticsSummary),
                ("Picture", picture ?? "none"),
                ("Screen recording", state.screenRecordingAllowed ? "allowed" : "not allowed"),
                ("Input events", CGPreflightPostEventAccess() ? "allowed" : "not allowed"),
                ("USB link", snapshot.usbLink.map { "\($0.protocolName) \($0.speed)" } ?? "unknown"),
                ("Wi-Fi sharing", wifi.isSharing ? "on, port \(wifi.port)" : "off"),
                ("Wi-Fi paired tablets", "\(wifi.tablets.count)"),
                ("Wi-Fi local addresses", "\(wifi.addresses.count)"),
                ("Wi-Fi interface", state.wifi.interface.isEmpty ? "automatic" : "selected"),
                ("Wi-Fi USB auto-pair", state.wifi.autoPairUSB ? "on" : "off"),
            ] as [(String, String)],
            events: DiagnosticsLog.shared.recent())
    }
}
