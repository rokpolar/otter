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
