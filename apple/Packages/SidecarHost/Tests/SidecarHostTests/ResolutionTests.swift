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

    func testFit2560KeepsTheTabletRatioAndNeverScalesUp() {
        XCTAssertEqual(resolved(3200, 2000, .fit2560), [2560, 1600])
        XCTAssertEqual(resolved(2000, 3200, .fit2560), [1600, 2560])
        XCTAssertEqual(resolved(2960, 1848, .fit2560), [2560, 1598])
        XCTAssertEqual(resolved(2560, 1440, .fit2560), [2560, 1440])
        XCTAssertEqual(resolved(1920, 1200, .fit2560), [1920, 1200])
        XCTAssertEqual(resolved(4096, 4096, .fit2560), [2400, 2400])
    }

    func testTheNoteNamesTheSideThatLimitsThePicture() throws {
        func note(_ width: Int, _ height: Int, _ choice: ResolutionChoice, wifi: Bool = true) -> String? {
            StreamPreferences(resolution: choice, fps: .fps30, bitrate: .mbps8)
                .resolutionNote(for: TabletSize(width: width, height: height), overWifi: wifi)
        }
        for wifi in [true, false] {
            let reduced = try XCTUnwrap(note(3200, 2000, .fit1920, wifi: wifi))
            XCTAssertTrue(reduced.contains("3200×2000") && reduced.contains("1920×1200"), reduced)
            XCTAssertNil(note(3200, 2000, .followTablet, wifi: wifi))
            XCTAssertNil(note(1920, 1200, .fit1920, wifi: wifi))
            XCTAssertNil(note(2560, 1600, .fit2560, wifi: wifi))
            XCTAssertNil(note(1591, 1851, .fit1920, wifi: wifi))  // rounded to even
        }
        XCTAssertNotNil(note(3200, 2000, .fit2560))
        // The tablet's Wi-Fi default is 1920, so raising only this Mac's setting changes nothing.
        for choice in [ResolutionChoice.fit2560, .followTablet] {
            XCTAssertTrue(try XCTUnwrap(note(1920, 1200, choice)).contains("1920×1200"))
            XCTAssertNil(note(1920, 1200, choice, wifi: false))
        }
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
