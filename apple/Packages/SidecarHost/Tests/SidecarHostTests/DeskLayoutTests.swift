import XCTest

@testable import SidecarHost

final class DeskLayoutTests: XCTestCase {
    private let mac = LayoutDisplay(id: 1, uuid: "mac", bounds: CGRect(x: 0, y: 0, width: 1512, height: 982))
    private let monitor = LayoutDisplay(id: 2, uuid: "monitor", bounds: CGRect(x: 1512, y: -200, width: 2560, height: 1440))

    private func layout(
        _ displays: [LayoutDisplay], _ edge: DisplayPosition = .right, anchor: String? = nil, offset: Double = 0,
        mode: DisplayMode = .extend, distance: DeskLayout.Distance = .docked
    ) -> DeskLayout {
        DeskLayout(
            displays: displays, mainID: 1, placement: TabletPlacement(anchor: anchor, edge: edge, offset: offset),
            mode: mode, distance: distance)
    }

    private func center(_ rect: CGRect) -> CGPoint { CGPoint(x: rect.midX, y: rect.midY) }

    func testEverythingFitsAndExtendingNeverOverlaps() {
        let stage = CGRect(origin: .zero, size: DeskLayout.stage)
        for displays in [[mac], [mac, monitor]] {
            for anchor in displays.map(\.uuid) {
                for edge in DisplayPosition.allCases {
                    for distance in [DeskLayout.Distance.docked, .paused, .connecting, .lost, .apart] {
                        let layout = layout(displays, edge, anchor: anchor, distance: distance)
                        XCTAssertTrue(stage.contains(layout.tablet), "\(anchor) \(edge) \(distance)")
                        for host in layout.hosts { XCTAssertTrue(stage.contains(host.frame)) }
                        XCTAssertFalse(
                            layout.tablet.insetBy(dx: 0.5, dy: 0.5).intersects(layout.anchor.frame))
                    }
                }
            }
        }
    }

    func testDroppingWhereItSitsKeepsTheArrangement() {
        for displays in [[mac], [mac, monitor]] {
            for display in displays {
                for edge in DisplayPosition.allCases {
                    for offset in [0, 0.3, -0.3] {
                        let layout = layout(displays, edge, anchor: display.uuid, offset: offset)
                        // An edge that faces the other display belongs to both.
                        if layout.hosts.contains(where: { $0.id != display.id && $0.frame.intersects(layout.tablet) }) {
                            continue
                        }
                        guard case .extend(let placement) = layout.drop(at: center(layout.tablet)) else {
                            XCTFail("\(display.uuid) \(edge)")
                            continue
                        }
                        XCTAssertEqual(placement.edge, edge)
                        XCTAssertEqual(placement.anchor, display.uuid)
                        XCTAssertEqual(placement.offset, offset, accuracy: 0.001)
                    }
                }
            }
        }
    }

    func testDroppingOnAScreenMirrors() {
        let layout = layout([mac, monitor])
        for host in layout.hosts { XCTAssertEqual(layout.drop(at: center(host.frame)), .mirror) }
    }

    func testMirroringOverlapsUntilTheTabletIsGone() {
        for distance in [DeskLayout.Distance.docked, .paused, .connecting] {
            let layout = layout([mac], mode: .mirror, distance: distance)
            XCTAssertTrue(layout.tablet.intersects(layout.anchor.frame))
        }
        let apart = layout([mac], mode: .mirror, distance: .apart)
        XCTAssertFalse(apart.tablet.intersects(apart.anchor.frame))
    }

    func testDistanceGrowsAsTheConnectionGetsWeaker() {
        let gaps = [DeskLayout.Distance.docked, .paused, .connecting, .lost, .apart].map { distance -> CGFloat in
            let layout = layout([mac], distance: distance)
            return layout.tablet.minX - layout.anchor.frame.maxX
        }
        XCTAssertEqual(gaps, gaps.sorted())
        XCTAssertEqual(gaps[0], 6, accuracy: 0.01)
    }

    func testAMissingAnchorFallsBackToTheMainDisplay() {
        XCTAssertEqual(layout([monitor, mac], anchor: "gone").anchor.id, mac.id)
    }
}
