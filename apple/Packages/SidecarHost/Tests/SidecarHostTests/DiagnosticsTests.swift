import XCTest

@testable import SidecarHost

final class DiagnosticsTests: XCTestCase {
    func testLogKeepsOnlyTheLatestLines() {
        let log = DiagnosticsLog(capacity: 3)
        for number in 0..<5 { log.add("event \(number)") }
        XCTAssertEqual(log.recent().map { String($0.split(separator: " ", maxSplits: 1)[1]) }, ["event 2", "event 3", "event 4"])
    }

    func testReportListsFactsThenEvents() {
        let text = DiagnosticsReport.build(facts: ["App": "1.1.0 (2)", "macOS": "15.6"], events: ["12:00:00.000 waiting: x | y"])
        let lines = text.split(separator: "\n", omittingEmptySubsequences: false).map(String.init)
        XCTAssertEqual(Array(lines.prefix(3)), ["Otter host diagnostics", "App: 1.1.0 (2)", "macOS: 15.6"])
        XCTAssertTrue(text.hasSuffix("Recent events (1):\n12:00:00.000 waiting: x | y\n"))
        XCTAssertTrue(DiagnosticsReport.build(facts: [:], events: []).hasSuffix("Recent events (0):\nnone\n"))
    }

    func testSettingsReadAsRawValues() {
        let preferences = StreamPreferences(resolution: .fit1920, fps: .followTablet, bitrate: .followTablet)
        XCTAssertEqual(
            preferences.diagnosticsSummary,
            "mode=extend resolution=fit1920 fps=followTablet bitrate=followTablet scale=100%")
    }
}
