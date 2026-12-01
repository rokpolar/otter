import CoreGraphics
import XCTest

@testable import SidecarHost

final class DisplayArrangerTests: XCTestCase {
    let main = LayoutDisplay(id: 1, uuid: "external", bounds: CGRect(x: 0, y: 0, width: 2400, height: 1200))
    let mac = LayoutDisplay(id: 2, uuid: "builtin", bounds: CGRect(x: -1400, y: -100, width: 1400, height: 900))
    let size = CGSize(width: 1000, height: 700)

    func testOffCenterDragRestoresRelativeToMovedMonitor() throws {
        let hosts = [main, mac]
        let drop = CGPoint(x: -1234, y: -800)
        let dock = try XCTUnwrap(DisplayArranger.nearest(to: drop, size: size, hosts: hosts))
        XCTAssertEqual(dock.frame.origin, drop)
        XCTAssertEqual(dock.placement.anchor, mac.uuid)
        XCTAssertEqual(dock.placement.edge, .above)
        let moved = LayoutDisplay(id: 88, uuid: mac.uuid, bounds: mac.bounds.offsetBy(dx: 5000, dy: 0))
        let restored = try XCTUnwrap(DisplayArranger.resolve(dock.placement, size: size, hosts: [main, moved], mainID: 1))
        XCTAssertEqual(restored.frame.origin, CGPoint(x: 3766, y: -800))
    }

    func testSnapsToAvailablePortionOfSharedEdge() throws {
        let dock = try XCTUnwrap(DisplayArranger.resolve(TabletPlacement(anchor: main.uuid, edge: .left),
                                                         size: size, hosts: [main, mac], mainID: 1))
        XCTAssertEqual(dock.frame.origin, CGPoint(x: -1000, y: 800))
        XCTAssertTrue(dock.frame.intersection(mac.bounds).isEmpty)
    }

    func testDisconnectedAnchorFallsBackToMain() throws {
        let saved = TabletPlacement(anchor: "unplugged", edge: .below)
        let dock = try XCTUnwrap(DisplayArranger.resolve(saved, size: size, hosts: [mac, main], mainID: 1))
        XCTAssertEqual(dock.frame.origin, CGPoint(x: 700, y: 1200))
    }

    func testLegacyPreferenceAndPlacementRoundTrip() {
        let suite = UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set("left", forKey: "displayPosition")
        XCTAssertEqual(TabletPlacement.load(from: defaults), TabletPlacement(edge: .left))
        let saved = TabletPlacement(anchor: mac.uuid, edge: .above, offset: -0.21)
        saved.save(to: defaults)
        XCTAssertEqual(TabletPlacement.load(from: defaults), saved)
    }
}

final class LegacyDefaultsMigrationTests: XCTestCase {
    private func makeDefaults() -> UserDefaults {
        let name = "otter.tests.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        addTeardownBlock { defaults.removePersistentDomain(forName: name) }
        return defaults
    }

    func testCopiesLegacySettingsIntoEmptyDomain() {
        let defaults = makeDefaults()
        AppState.migrateLegacyDefaults(
            to: defaults, legacy: ["fps": "30", "NSWindow Frame main": "x"])
        XCTAssertEqual(defaults.string(forKey: "fps"), "30")
        XCTAssertNil(defaults.object(forKey: "NSWindow Frame main"))
    }

    func testKeepsSettingsAlreadySavedUnderNewIdentifier() {
        let defaults = makeDefaults()
        defaults.set("60", forKey: "fps")
        AppState.migrateLegacyDefaults(to: defaults, legacy: ["fps": "30", "bitrate": "8"])
        XCTAssertEqual(defaults.string(forKey: "fps"), "60")
        XCTAssertNil(defaults.object(forKey: "bitrate"))
    }
}
