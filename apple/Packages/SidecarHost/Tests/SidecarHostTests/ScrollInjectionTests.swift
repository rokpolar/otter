import CoreGraphics
import Foundation
import XCTest

@testable import SidecarHost

/// The scroll events the Mac host posts for GESTURE packets: trackpad-like pixel deltas
/// with gesture and momentum phases, following the finger.
final class ScrollInjectionTests: XCTestCase {
    private let bounds = CGRect(x: 0, y: 0, width: 1000, height: 500)

    private func gesture(_ phase: UInt8, dx: Int16 = 0, dy: Int16 = 0) -> GestureMessage {
        var data = Data([0, phase, 0, 0, 0, 0])
        for value in [dx, dy] {
            let bits = UInt16(bitPattern: value)
            data.append(contentsOf: [UInt8(bits & 0xFF), UInt8(bits >> 8)])
        }
        return GestureMessage(data: data)!
    }

    private func post(_ gestures: [GestureMessage]) -> [(dx: Int64, dy: Int64, scroll: Int64, momentum: Int64)] {
        var state = InputInjector.ScrollState()
        return gestures.map { gesture in
            let event = InputInjector.scrollEvent(gesture, in: bounds, state: &state, source: nil)!
            return (
                event.getIntegerValueField(.scrollWheelEventPointDeltaAxis2),
                event.getIntegerValueField(.scrollWheelEventPointDeltaAxis1),
                event.getIntegerValueField(InputInjector.scrollPhaseField),
                event.getIntegerValueField(InputInjector.momentumPhaseField)
            )
        }
    }

    func testContentFollowsTheFingerWithGesturePhases() {
        // 6554/65535 of 500 px = 50 px down, -1311/65535 of 1000 px = 20 px left
        let events = post([gesture(0), gesture(1, dx: -1311, dy: 6554), gesture(2)])
        XCTAssertEqual(events.map(\.scroll), [1, 2, 4])
        XCTAssertEqual(events.map(\.momentum), [0, 0, 0])
        XCTAssertEqual(events[1].dy, 50)
        XCTAssertEqual(events[1].dx, -20)
    }

    func testMomentumBeginsContinuesAndEnds() {
        let events = post([gesture(0), gesture(2), gesture(3, dy: 655), gesture(3, dy: 655), gesture(4)])
        XCTAssertEqual(events.map(\.momentum), [0, 0, 1, 2, 3])
        XCTAssertEqual(events[2...].map(\.scroll), [0, 0, 0])
    }

    func testSubPixelMovementIsNotLost() {
        // 66/65535 of 500 px is about 0.5 px: every second step scrolls one pixel.
        let steps = [gesture(0)] + Array(repeating: gesture(1, dy: 66), count: 4)
        XCTAssertEqual(post(steps).map(\.dy).reduce(0, +), 2)
    }
}
