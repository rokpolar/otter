import CoreGraphics
import XCTest

@testable import SidecarHost

/// Drawing apps read the proximity capability mask to decide which pen axes to use.
final class PenProximityTests: XCTestCase {
    func testProximityAnnouncesTiltAndPressure() throws {
        let event = try XCTUnwrap(
            InputInjector.proximityEvent(enter: 1, pointerType: 1, at: CGPoint(x: 10, y: 10), source: nil))
        let mask = event.getIntegerValueField(.tabletProximityEventCapabilityMask)
        // NX_TABLET_CAPABILITY_ABSX, ABSY, TILTX, TILTY, PRESSURE in IOLLEvent.h
        for bit: Int64 in [0x0002, 0x0004, 0x0080, 0x0100, 0x0400] {
            XCTAssertEqual(mask & bit, bit, String(format: "missing 0x%04x", bit))
        }
        // Tangential pressure and orientation are not sent, so they are not announced.
        XCTAssertEqual(mask & (0x0800 | 0x1000), 0)
        XCTAssertEqual(event.getIntegerValueField(.tabletProximityEventEnterProximity), 1)
    }
}
