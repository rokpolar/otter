import XCTest

@testable import SidecarHost

/// The default sends long side 1920 at the device's ratio; the Python hosts use the same rule.
final class ResolutionTests: XCTestCase {
    private func resolved(_ width: Int, _ height: Int, _ choice: ResolutionChoice = .fit1920) -> [Int] {
        let preferences = StreamPreferences(
            resolution: choice, fps: .followTablet, bitrate: .followTablet, mode: .extend, displayScale: .standard)
        let result = preferences.resolve(tabletWidth: width, tabletHeight: height, tabletFps: 60, tabletBitrate: 18)
        return [result.width, result.height]
    }

    func testDefaultKeepsTheTabletRatioAt1920Wide() {
        XCTAssertEqual(ResolutionChoice.allCases.first, .fit1920)
        XCTAssertEqual(resolved(3200, 2000), [1920, 1200])
        XCTAssertEqual(resolved(2560, 1440), [1920, 1080])
        XCTAssertEqual(resolved(2960, 1848), [1920, 1198])
        XCTAssertEqual(resolved(1280, 800), [1280, 800])
    }

    func testPortraitStaysPortrait() {
        XCTAssertEqual(resolved(1080, 2400), [864, 1920])  // phone held upright
        XCTAssertEqual(resolved(2000, 3200), [1200, 1920])
        XCTAssertEqual(resolved(2000, 3200, .p1600), [1000, 1600])
        XCTAssertEqual(resolved(2000, 3200, .followTablet), [2000, 3200])
        // Small or 3:4 screens keep their orientation and ratio (#36), both ways round.
        XCTAssertEqual(resolved(480, 854), [640, 1138])
        XCTAssertEqual(resolved(854, 480), [1138, 640])
        XCTAssertEqual(resolved(480, 854, .p1600), [1000, 1600])
        XCTAssertEqual(resolved(3000, 4000), [1440, 1920])
        XCTAssertEqual(resolved(4000, 3000), [1920, 1440])
    }

    func testEncoderLimitsKeepTheRatio() {
        XCTAssertEqual(resolved(8192, 8192, .followTablet), [2400, 2400])
        XCTAssertEqual(resolved(3000, 4000, .followTablet), [2400, 3200])
        XCTAssertEqual(resolved(4000, 3000, .followTablet), [3200, 2400])
        XCTAssertEqual(resolved(320, 200, .followTablet), [1024, 640])
    }

    func testOtherChoicesAreUnchanged() {
        XCTAssertEqual(resolved(3200, 2000, .followTablet), [3200, 2000])
        XCTAssertEqual(resolved(3200, 2000, .p1600), [1600, 1000])
    }
}
