import XCTest

@testable import SidecarHost

/// The default sends 1920 wide at the tablet's ratio; the Python hosts use the same rule.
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

    func testOtherChoicesAreUnchanged() {
        XCTAssertEqual(resolved(3200, 2000, .followTablet), [3200, 2000])
        XCTAssertEqual(resolved(3200, 2000, .p1600), [1600, 1000])
    }
}
