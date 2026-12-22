import Combine
import Foundation
import XCTest

@testable import SidecarHost

/// A connection left open for hours must cost nothing while nothing changes.
final class QuietConnectionTests: XCTestCase {
    private func streaming(fps: Int, congested: Bool = false) -> SessionSnapshot {
        SessionSnapshot(
            state: .streaming, detail: "1920×1200, \(fps) fps",
            video: VideoSettings(width: 1920, height: 1200, fps: 60, bitrateMbps: 8),
            measuredFps: fps, transferMbps: Double(fps), framesDropped: fps, wifiCongested: congested, link: .wifi)
    }

    /// The Wi-Fi service looks every second; the windows are redrawn only when it finds something.
    func testRefreshWithoutChangesAnnouncesNothing() {
        let name = "otter.tests.quiet"
        let defaults = UserDefaults(suiteName: name)!
        defer { defaults.removePersistentDomain(forName: name) }
        let wifi = WifiService(secrets: InMemorySecretStore(), defaults: defaults)
        wifi.refresh()
        var changes = 0
        let observer = wifi.objectWillChange.sink { changes += 1 }
        defer { observer.cancel() }
        for _ in 0..<5 { wifi.refresh() }
        XCTAssertEqual(changes, 0)
    }

    func testNewMeasurementsRedrawOnlyTheirLine() {
        let state = AppState()
        state.apply(streaming(fps: 30))
        var windows = 0
        var line = 0
        let observers = [
            state.objectWillChange.sink { windows += 1 },
            state.measurements.objectWillChange.sink { line += 1 },
        ]
        defer { observers.forEach { $0.cancel() } }

        state.apply(streaming(fps: 31))
        XCTAssertEqual(windows, 0)
        XCTAssertEqual(line, 1)
        XCTAssertEqual(state.snapshot.measuredFps, 31)

        state.apply(streaming(fps: 31))
        XCTAssertEqual(line, 1)

        state.apply(streaming(fps: 31, congested: true))
        XCTAssertEqual(windows, 1)

        state.apply(SessionSnapshot(state: .waiting))
        XCTAssertGreaterThan(windows, 1)
        XCTAssertEqual(state.memory.lostLink, .wifi)
    }

    func testIdleWaitsGrowButKeepTheDeadline() {
        var idle = IdleWait()
        XCTAssertEqual(idle.next(until: nil, now: 0), 0.01)
        XCTAssertEqual(idle.next(until: nil, now: 0), 0.02)
        for _ in 0..<10 { _ = idle.next(until: nil, now: 0) }
        XCTAssertEqual(idle.next(until: nil, now: 0), IdleWait.longest)
        XCTAssertEqual(idle.next(until: 5.125, now: 5), 0.125)
        XCTAssertEqual(idle.next(until: 5, now: 6), 0)
    }

    /// The discovery worker sleeps until it is needed; stopping it must still be immediate.
    func testStoppingQuietDiscoveryIsImmediate() throws {
        let responder = DiscoveryResponder(
            advert: .init(tcpPort: 1, hostHint: Data(count: 8), label: "test", pairingOpen: false),
            configuration: .init(port: 0, joinGroup: false, announceDelays: []))
        _ = try responder.start()
        Thread.sleep(forTimeInterval: 0.2)
        let started = ProcessInfo.processInfo.systemUptime
        responder.stop()
        XCTAssertLessThan(ProcessInfo.processInfo.systemUptime - started, 0.5)
    }
}
